#!/usr/bin/env python3
"""
Download individual database tables to CSV files in parallel.

This script downloads specified tables from specified schemas as fast as possible
using multithreading for parallel downloads. Existing CSV files will be overwritten.
"""

import csv
import sys
import os
from pathlib import Path
from typing import List, Dict, Optional, Tuple
import time

# Increase CSV field size limit
csv.field_size_limit(sys.maxsize)

# Set stderr to be line-buffered for immediate progress output
# This ensures progress updates appear in real-time, not just at the end
try:
    sys.stderr.reconfigure(line_buffering=True)
except (AttributeError, ValueError):
    # Python < 3.7 or reconfigure not available
    # Explicit flushes will handle this case
    pass

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

# Handle both relative and absolute imports (for direct execution)
try:
    from .connection import get_connection, execute_query, OracleConnectionError
except ImportError:
    # If relative import fails, try absolute import
    from db.connection import get_connection, execute_query, OracleConnectionError

import oracledb


def get_table_columns(connection, schema: str, table_name: str) -> List[Tuple[str, str]]:
    """
    Get column names and data types for a table.
    
    Args:
        connection: Oracle database connection
        schema: Schema name (e.g., 'CSTORE_C11_PROD')
        table_name: Table name
        
    Returns:
        List of (column_name, data_type) tuples
    """
    query = """
    SELECT column_name, data_type
    FROM all_tab_columns
    WHERE owner = :schema
      AND table_name = :table_name
    ORDER BY column_id
    """
    try:
        results = execute_query(connection, query, {'schema': schema, 'table_name': table_name})
        return [(row[0], row[1]) for row in results]
    except Exception as e:
        print(f"  Warning: Could not get columns for {schema}.{table_name}: {e}", file=sys.stderr)
        return []


def read_lob_value(lob, max_lob_size: Optional[int] = None) -> Optional[str]:
    """
    Read LOB value, handling both CLOB and BLOB types.
    Can truncate large LOBs to improve performance.
    
    Args:
        lob: LOB object from Oracle
        max_lob_size: Maximum size to read in bytes. If None, reads entire LOB.
                      If LOB is larger, truncates and adds indicator.
        
    Returns:
        String representation of LOB, or None if empty
    """
    if lob is None:
        return None
    
    try:
        if isinstance(lob, oracledb.LOB):
            # Read the LOB
            lob_size = lob.size()
            if lob_size == 0:
                return None
            
            # Truncate if max_lob_size is specified and LOB is larger
            read_size = None
            if max_lob_size is not None and lob_size > max_lob_size:
                read_size = max_lob_size
            
            # For CLOB, read as string
            if lob.type == oracledb.DB_TYPE_CLOB:
                if read_size:
                    content = lob.read(amount=read_size)
                    return f"{content}...<TRUNCATED: {lob_size:,} bytes total, showing first {max_lob_size:,} bytes>"
                else:
                    return lob.read()
            # For BLOB, read as bytes and decode (may fail for binary data)
            elif lob.type == oracledb.DB_TYPE_BLOB:
                try:
                    if read_size:
                        content = lob.read(amount=read_size).decode('utf-8', errors='replace')
                        return f"{content}...<TRUNCATED: {lob_size:,} bytes total, showing first {max_lob_size:,} bytes>"
                    else:
                        return lob.read().decode('utf-8', errors='replace')
                except:
                    return f"<BLOB: {lob_size:,} bytes>"
        else:
            # Already a string or other type
            return str(lob) if lob is not None else None
    except Exception as e:
        return f"<LOB read error: {str(e)}>"


def download_table_to_csv(connection, schema: str, table_name: str, output_path: Path, 
                          batch_size: int = 10000, progress_interval: int = 10000, flush_interval: int = 50000,
                          max_lob_size: Optional[int] = None):
    """
    Download a table to CSV file, handling LOB columns appropriately.
    Optimized for high-speed downloads with progress reporting.
    
    Args:
        connection: Oracle database connection
        schema: Schema name
        table_name: Table name
        output_path: Path to output CSV file (will overwrite existing file)
        batch_size: Number of rows to fetch per batch (default: 10000)
        progress_interval: Report progress every N rows (default: 10000). Progress also prints every 15 seconds.
        flush_interval: Flush CSV file to disk every N rows (default: 50000)
        max_lob_size: Maximum LOB size to read in bytes. If None, reads entire LOB (default: None).
                      Set to a value like 1048576 (1MB) to truncate large LOBs and improve performance.
        
    Returns:
        Total number of rows downloaded
    """
    # Get all columns for the table
    columns = get_table_columns(connection, schema, table_name)
    if not columns:
        # Fallback: use SELECT *
        column_names = None
        query = f"SELECT * FROM {schema}.{table_name}"
    else:
        column_names = [col[0] for col in columns]
        
        # Build SELECT query with all columns
        cols_str = ", ".join(column_names)
        query = f"SELECT {cols_str} FROM {schema}.{table_name}"
    
    # Execute query and fetch results
    cursor = connection.cursor()
    
    # Optimize fetch array size for better performance
    # This tells Oracle how many rows to fetch per network round trip
    cursor.arraysize = batch_size
    
    cursor.execute(query)
    
    # Get column names from cursor if we don't have them
    if column_names is None:
        column_names = [desc[0] for desc in cursor.description]
    
    # Write to CSV, handling LOB columns while cursor is still open
    # (LOBs need the cursor/connection to be open to read them)
    # Using 'w' mode will overwrite existing files
    row_count = 0
    last_progress_print = 0
    last_flush_count = 0
    last_time_print = time.time()
    last_heartbeat_time = time.time()
    progress_time_interval = 15  # Print progress every 15 seconds regardless of row count
    heartbeat_interval = 10  # Show heartbeat every 10 seconds to indicate we're still working
    
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(column_names)
        
        # Process rows in batches to handle LOBs properly
        # (LOBs need cursor to be open, so we process while fetching)
        rows = cursor.fetchmany(batch_size)
        
        while rows:
            # Process batch of rows
            for row in rows:
                row_count += 1
                
                # Show heartbeat if needed (less frequent to reduce overhead)
                current_heartbeat_time = time.time()
                if current_heartbeat_time - last_heartbeat_time >= heartbeat_interval:
                    print(f"  {schema}.{table_name}: Processing row {row_count:,}...", file=sys.stderr, flush=True)
                    sys.stderr.flush()
                    last_heartbeat_time = current_heartbeat_time
                
                # Process row, converting LOBs to strings while cursor is open
                processed_row = []
                for col_idx, value in enumerate(row):
                    if isinstance(value, oracledb.LOB):
                        # Read LOB with optional truncation
                        lob_value = read_lob_value(value, max_lob_size)
                        processed_row.append(lob_value)
                    else:
                        processed_row.append(value)
                
                writer.writerow(processed_row)
                
                # Update heartbeat time after completing a row
                last_heartbeat_time = time.time()
            
            # Flush the CSV file periodically to prevent memory buildup
            # Flush every flush_interval rows to balance memory usage and performance
            if row_count - last_flush_count >= flush_interval:
                f.flush()
                last_flush_count = row_count
            
            # Print progress periodically (row-based or time-based)
            current_time = time.time()
            time_since_last_print = current_time - last_time_print
            rows_since_last_print = row_count - last_progress_print
            
            if rows_since_last_print >= progress_interval or time_since_last_print >= progress_time_interval:
                elapsed = current_time - last_time_print
                rate = rows_since_last_print / elapsed if elapsed > 0 else 0
                print(f"  {schema}.{table_name}: {row_count:,} rows downloaded (rate: {rate:,.0f} rows/sec)...", file=sys.stderr, flush=True)
                sys.stderr.flush()  # Explicit flush to ensure immediate output
                last_progress_print = row_count
                last_time_print = current_time
            
            # Fetch next batch
            rows = cursor.fetchmany(batch_size)
        
        # Final flush to ensure all data is written
        f.flush()
    
    cursor.close()
    return row_count


def download_table_with_connection(schema: str, table_name: str, output_path: Path,
                                   batch_size: int = 10000, progress_interval: int = 10000, flush_interval: int = 50000,
                                   max_lob_size: Optional[int] = None) -> Tuple[str, bool, Optional[str], int]:
    """
    Wrapper function to download a table using its own database connection.
    
    Args:
        schema: Schema name
        table_name: Table name
        output_path: Path to output CSV file (will overwrite existing file)
        batch_size: Number of rows to fetch per batch (default: 10000)
        progress_interval: Report progress every N rows (default: 10000). Progress also prints every 15 seconds.
        flush_interval: Flush CSV file to disk every N rows (default: 50000)
        max_lob_size: Maximum LOB size to read in bytes. If None, reads entire LOB (default: None).
        
    Returns:
        Tuple of (table_name, success: bool, error_message: Optional[str], row_count: int)
    """
    print(f"Starting download: {schema}.{table_name} -> {output_path.name}", file=sys.stderr, flush=True)
    if max_lob_size:
        print(f"  LOBs will be truncated to {max_lob_size:,} bytes for performance", file=sys.stderr, flush=True)
    sys.stderr.flush()  # Explicit flush to ensure immediate output
    start_time = time.time()
    
    try:
        with get_connection() as conn:
            row_count = download_table_to_csv(
                conn, schema, table_name, output_path, batch_size, progress_interval, flush_interval, max_lob_size
            )
        
        elapsed = time.time() - start_time
        print(f"✓ Completed: {schema}.{table_name} - {row_count:,} rows in {elapsed:.1f}s", file=sys.stderr, flush=True)
        sys.stderr.flush()  # Explicit flush to ensure immediate output
        return (table_name, True, None, row_count)
    except Exception as e:
        error_msg = str(e)
        elapsed = time.time() - start_time
        print(f"✗ Failed: {schema}.{table_name} after {elapsed:.1f}s - {error_msg}", file=sys.stderr, flush=True)
        sys.stderr.flush()  # Explicit flush to ensure immediate output
        return (table_name, False, error_msg, 0)


def download_tables(tables: List[Tuple[str, str]], output_dir: Path, 
                    batch_size: int = 10000, progress_interval: int = 10000, flush_interval: int = 50000,
                    max_lob_size: Optional[int] = None):
    """
    Download multiple tables sequentially.
    
    Args:
        tables: List of (schema, table_name) tuples
        output_dir: Directory to save CSV files (existing files will be overwritten)
        batch_size: Number of rows to fetch per batch (default: 10000)
        progress_interval: Report progress every N rows (default: 10000)
        flush_interval: Flush CSV file to disk every N rows (default: 50000)
        max_lob_size: Maximum LOB size to read in bytes. If None, reads entire LOB (default: None).
                      Set to a value like 1048576 (1MB) to truncate large LOBs and improve performance.
    """
    # Ensure output directory exists
    output_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"Downloading {len(tables)} table(s) to: {output_dir}", file=sys.stderr)
    print(f"Batch size: {batch_size:,} rows, Progress updates every {progress_interval:,} rows or every 15 seconds", file=sys.stderr)
    print(f"Existing files will be overwritten", file=sys.stderr)
    print(file=sys.stderr)
    
    start_time = time.time()
    summary = {'success': [], 'failed': []}
    
    # Execute downloads sequentially
    for schema, table_name in tables:
        output_path = output_dir / f"{table_name}.csv"
        try:
            result_table_name, success, error_msg, row_count = download_table_with_connection(
                schema, table_name, output_path, batch_size, progress_interval, flush_interval, max_lob_size
            )
            if success:
                summary['success'].append((schema, result_table_name, row_count))
            else:
                summary['failed'].append((schema, result_table_name, error_msg))
        except Exception as e:
            summary['failed'].append((schema, table_name, str(e)))
            print(f"✗ {schema}.{table_name}: Exception - {e}", file=sys.stderr, flush=True)
    
    elapsed_time = time.time() - start_time
    
    # Print summary
    print(file=sys.stderr)
    print("=" * 60, file=sys.stderr)
    print("Download Summary", file=sys.stderr)
    print("=" * 60, file=sys.stderr)
    
    print(f"\nSuccessfully downloaded: {len(summary['success'])}", file=sys.stderr)
    for schema, table_name, row_count in summary['success']:
        print(f"  ✓ {schema}.{table_name}: {row_count:,} rows", file=sys.stderr)
    
    if summary['failed']:
        print(f"\nFailed: {len(summary['failed'])}", file=sys.stderr)
        for schema, table_name, error_msg in summary['failed']:
            print(f"  ✗ {schema}.{table_name}: {error_msg}", file=sys.stderr)
    
    print(f"\nTotal time: {elapsed_time:.2f} seconds", file=sys.stderr)
    print(f"All files saved to: {output_dir}", file=sys.stderr)


def main():
    """Main entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Download individual database tables to CSV files sequentially',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Download CMDATA and CMOBJPROPS5 from CSTORE_C11_PROD schema
  python db/download_tables.py --schema CSTORE_C11_PROD --tables CMDATA CMOBJPROPS5
  
  # Download with LOB truncation for better performance (truncate LOBs to 1MB)
  python db/download_tables.py --schema CSTORE_C11_PROD --tables CMDATA CMOBJPROPS5 \\
      --max-lob-size 1048576
  
  # Download with custom output directory
  python db/download_tables.py --schema CSTORE_C11_PROD --tables CMDATA CMOBJPROPS5 \\
      --output-dir data/cstore
        """
    )
    parser.add_argument(
        '--schema',
        required=True,
        help='Schema name (e.g., CSTORE_C11_PROD, ASTORE_C11_PROD)'
    )
    parser.add_argument(
        '--tables',
        nargs='+',
        required=True,
        help='Table names to download (space-separated)'
    )
    parser.add_argument(
        '--output-dir',
        default='data/cstore',
        help='Output directory for CSV files (default: data/cstore). Existing files will be overwritten.'
    )
    parser.add_argument(
        '--batch-size',
        type=int,
        default=10000,
        help='Number of rows to fetch per batch (default: 10000, increase for larger tables)'
    )
    parser.add_argument(
        '--progress-interval',
        type=int,
        default=10000,
        help='Report progress every N rows (default: 10000). Progress also prints every 15 seconds regardless of row count.'
    )
    parser.add_argument(
        '--flush-interval',
        type=int,
        default=50000,
        help='Flush CSV file to disk every N rows (default: 50000). This prevents memory buildup.'
    )
    parser.add_argument(
        '--max-lob-size',
        type=int,
        default=None,
        help='Maximum LOB size to read in bytes (default: None, reads entire LOB). '
             'Set to a value like 1048576 (1MB) to truncate large LOBs and dramatically improve performance. '
             'Truncated LOBs will include a note indicating the full size.'
    )
    
    args = parser.parse_args()
    
    # Build list of (schema, table_name) tuples
    tables = [(args.schema, table) for table in args.tables]
    output_dir = Path(args.output_dir)
    
    try:
        download_tables(tables, output_dir, args.batch_size, args.progress_interval, args.flush_interval, args.max_lob_size)
    except OracleConnectionError as e:
        print(f"Database connection error: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error during download: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()

