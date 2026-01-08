#!/usr/bin/env python3
"""
Download all CSTORE_C11_PROD and ASTORE_C11_PROD tables to CSV files.

This script downloads all database tables needed to build a local database:
- Content Store (CSTORE_C11_PROD): All metadata tables
- Audit Store (ASTORE_C11_PROD): Execution history tables (last 90 days)
"""

import csv
import sys
import os
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock, Thread
import time

# Increase CSV field size limit
csv.field_size_limit(sys.maxsize)

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

# Handle both relative and absolute imports (for direct execution)
try:
    from .connection import get_connection, execute_query, OracleConnectionError
except ImportError:
    # If relative import fails, try absolute import
    from db.connection import get_connection, execute_query, OracleConnectionError

import oracledb

# Try to import tqdm for progress bar
try:
    from tqdm import tqdm
    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False


class ProgressTracker:
    """Thread-safe progress tracker for parallel downloads."""
    
    def __init__(self, total_tables: int):
        self.total = total_tables
        self.completed = 0
        self.failed = 0
        self.active = {}  # {table_name: start_time}
        self.lock = Lock()
        self.start_time = time.time()
        self._display_thread = None
        self._stop_display = False
        
    def start_table(self, table_name: str):
        """Mark a table as starting download."""
        with self.lock:
            self.active[table_name] = time.time()
    
    def complete_table(self, table_name: str, success: bool):
        """Mark a table as completed."""
        with self.lock:
            if table_name in self.active:
                del self.active[table_name]
            if success:
                self.completed += 1
            else:
                self.failed += 1
    
    def get_status(self) -> Dict:
        """Get current status (thread-safe)."""
        with self.lock:
            return {
                'completed': self.completed,
                'failed': self.failed,
                'active': dict(self.active),
                'total': self.total,
                'remaining': self.total - self.completed - self.failed - len(self.active)
            }
    
    def start_display(self):
        """Start the progress display thread."""
        self._stop_display = False
        self._display_thread = Thread(target=self._display_loop, daemon=True)
        self._display_thread.start()
    
    def stop_display(self):
        """Stop the progress display thread."""
        self._stop_display = True
        if self._display_thread:
            self._display_thread.join(timeout=1)
    
    def _display_loop(self):
        """Display progress updates in a loop."""
        last_update = 0
        update_interval = 0.5  # Update every 0.5 seconds
        
        while not self._stop_display:
            current_time = time.time()
            if current_time - last_update >= update_interval:
                self._print_status()
                last_update = current_time
            time.sleep(0.1)
        
        # Final update
        self._print_status()
    
    def _print_status(self):
        """Print current status (thread-safe)."""
        status = self.get_status()
        elapsed = time.time() - self.start_time
        
        # Calculate progress percentage
        progress_pct = (status['completed'] + status['failed']) / status['total'] * 100 if status['total'] > 0 else 0
        
        # Build progress bar (simple text-based)
        bar_width = 30
        filled = int(bar_width * progress_pct / 100)
        bar = "█" * filled + "░" * (bar_width - filled)
        
        # Build status line
        status_parts = [
            f"[{bar}] {progress_pct:.1f}%",
            f"{status['completed'] + status['failed']}/{status['total']}",
            f"✓{status['completed']}",
        ]
        
        if status['failed'] > 0:
            status_parts.append(f"✗{status['failed']}")
        
        if status['active']:
            active_count = len(status['active'])
            status_parts.append(f"⏳{active_count}")
        
        # Calculate ETA
        if elapsed > 0 and status['remaining'] > 0:
            rate = (status['completed'] + status['failed']) / elapsed
            if rate > 0:
                eta_seconds = status['remaining'] / rate
                if eta_seconds < 60:
                    eta_str = f"{int(eta_seconds)}s"
                elif eta_seconds < 3600:
                    eta_str = f"{int(eta_seconds//60)}m {int(eta_seconds%60)}s"
                else:
                    hours = int(eta_seconds // 3600)
                    mins = int((eta_seconds % 3600) // 60)
                    eta_str = f"{hours}h {mins}m"
                status_parts.append(f"ETA: {eta_str}")
        
        # Format elapsed time
        if elapsed < 60:
            elapsed_str = f"{int(elapsed)}s"
        elif elapsed < 3600:
            elapsed_str = f"{int(elapsed//60)}m {int(elapsed%60)}s"
        else:
            hours = int(elapsed // 3600)
            mins = int((elapsed % 3600) // 60)
            elapsed_str = f"{hours}h {mins}m"
        status_parts.append(f"Time: {elapsed_str}")
        
        # Clear line and print status
        print(f"\r{' ' * 150}\r", end='', file=sys.stderr)  # Clear line
        print(" ".join(status_parts), end='', file=sys.stderr, flush=True)
        
        # Print active tables if any (on same line if space, otherwise skip)
        if status['active'] and len(status['active']) <= 3:
            active_names = list(status['active'].keys())
            print(f" | Active: {', '.join(active_names)}", end='', file=sys.stderr, flush=True)


def ensure_directory(path: Path):
    """Ensure directory exists."""
    path.mkdir(parents=True, exist_ok=True)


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


def read_lob_value(lob) -> Optional[str]:
    """
    Read LOB value, handling both CLOB and BLOB types.
    
    Args:
        lob: LOB object from Oracle
        
    Returns:
        String representation of LOB, or None if empty
    """
    if lob is None:
        return None
    
    try:
        if isinstance(lob, oracledb.LOB):
            # Read the LOB
            if lob.size() == 0:
                return None
            # For CLOB, read as string
            if lob.type == oracledb.DB_TYPE_CLOB:
                return lob.read()
            # For BLOB, read as bytes and decode (may fail for binary data)
            elif lob.type == oracledb.DB_TYPE_BLOB:
                try:
                    return lob.read().decode('utf-8', errors='replace')
                except:
                    return f"<BLOB: {lob.size()} bytes>"
        else:
            # Already a string or other type
            return str(lob) if lob is not None else None
    except Exception as e:
        return f"<LOB read error: {str(e)}>"


def download_table_to_csv(connection, schema: str, table_name: str, output_path: Path, 
                          description: str, where_clause: str = "", params: Dict = None,
                          batch_size: int = 10000, progress_interval: int = 100000):
    """
    Download a table to CSV file, handling LOB columns appropriately.
    Optimized for high-speed parallel downloads.
    
    Args:
        connection: Oracle database connection
        schema: Schema name
        table_name: Table name
        output_path: Path to output CSV file
        description: Description for progress display
        where_clause: Optional WHERE clause (without WHERE keyword)
        params: Optional query parameters
        batch_size: Number of rows to fetch per batch (default: 10000)
        progress_interval: Report progress every N rows (default: 100000)
    """
    try:
        # Get all columns for the table
        columns = get_table_columns(connection, schema, table_name)
        if not columns:
            # Fallback: use SELECT *
            column_names = None
            query = f"SELECT * FROM {schema}.{table_name}"
            if where_clause:
                query += f" WHERE {where_clause}"
        else:
            column_names = [col[0] for col in columns]
            
            # Build SELECT query with all columns
            cols_str = ", ".join(column_names)
            query = f"SELECT {cols_str} FROM {schema}.{table_name}"
            if where_clause:
                query += f" WHERE {where_clause}"
        
        # Execute query and fetch results
        cursor = connection.cursor()
        
        # Optimize fetch array size for better performance
        # This tells Oracle how many rows to fetch per network round trip
        cursor.arraysize = batch_size
        
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)
        
        # Get column names from cursor if we don't have them
        if column_names is None:
            column_names = [desc[0] for desc in cursor.description]
        
        # Write to CSV, handling LOB columns while cursor is still open
        # (LOBs need the cursor/connection to be open to read them)
        row_count = 0
        
        with open(output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(column_names)
            
            # Process rows in batches to handle LOBs properly
            # (LOBs need cursor to be open, so we process while fetching)
            rows = cursor.fetchmany(batch_size)
            
            try:
                while rows:
                    # Process batch of rows
                    for row in rows:
                        row_count += 1
                        # Process row, converting LOBs to strings while cursor is open
                        processed_row = []
                        for value in row:
                            if isinstance(value, oracledb.LOB):
                                processed_row.append(read_lob_value(value))
                            else:
                                processed_row.append(value)
                        writer.writerow(processed_row)
                    
                    # Fetch next batch
                    rows = cursor.fetchmany(batch_size)
                    
                    # Progress updates are handled by ProgressTracker
                    # Skip individual table progress to avoid cluttering display
            finally:
                pass
        
        cursor.close()
        
        # Completion is tracked by ProgressTracker
        # No need to print here to avoid cluttering the progress display
        
    except Exception as e:
        # Errors are handled by the wrapper function
        import traceback
        traceback.print_exc()
        raise


def get_all_tables_in_schema(connection, schema: str) -> List[str]:
    """
    Get all table names in a schema.
    
    Args:
        connection: Oracle database connection
        schema: Schema name (e.g., 'CSTORE_C11_PROD')
        
    Returns:
        List of table names
    """
    query = """
    SELECT table_name 
    FROM all_tables 
    WHERE owner = :schema
    ORDER BY table_name
    """
    try:
        results = execute_query(connection, query, {'schema': schema})
        table_names = [row[0] for row in results]
        return table_names
    except Exception as e:
        print(f"  Warning: Could not get tables for schema {schema}: {e}", file=sys.stderr)
        return []


def table_has_timestamp_column(connection, schema: str, table_name: str, column_name: str = 'COGIPF_LOCALTIMESTAMP') -> bool:
    """
    Check if a table has a specific timestamp column (for date filtering).
    
    Args:
        connection: Oracle database connection
        schema: Schema name
        table_name: Table name
        column_name: Column name to check for (default: COGIPF_LOCALTIMESTAMP)
        
    Returns:
        True if column exists, False otherwise
    """
    query = """
    SELECT COUNT(*)
    FROM all_tab_columns
    WHERE owner = :schema
      AND table_name = :table_name
      AND column_name = :column_name
    """
    try:
        results = execute_query(connection, query, {
            'schema': schema,
            'table_name': table_name,
            'column_name': column_name
        })
        return results[0][0] > 0
    except:
        return False


def download_table_with_connection(schema: str, table_name: str, output_path: Path,
                                   description: str, where_clause: str = "", params: Dict = None,
                                   batch_size: int = 10000, progress_interval: int = 100000,
                                   progress_tracker: Optional[ProgressTracker] = None) -> Tuple[str, bool, Optional[str]]:
    """
    Wrapper function to download a table using its own database connection.
    This is used for parallel downloads where each thread needs its own connection.
    Optimized for high-speed parallel downloads.
    
    Args:
        schema: Schema name
        table_name: Table name
        output_path: Path to output CSV file
        description: Description for progress display
        where_clause: Optional WHERE clause (without WHERE keyword)
        params: Optional query parameters
        batch_size: Number of rows to fetch per batch (default: 10000)
        progress_interval: Report progress every N rows (default: 100000)
        progress_tracker: Optional progress tracker for status updates
        
    Returns:
        Tuple of (table_name, success: bool, error_message: Optional[str])
    """
    if progress_tracker:
        progress_tracker.start_table(table_name)
    
    try:
        with get_connection() as conn:
            download_table_to_csv(
                conn, schema, table_name, output_path,
                description, where_clause, params,
                batch_size, progress_interval
            )
        if progress_tracker:
            progress_tracker.complete_table(table_name, True)
        return (table_name, True, None)
    except Exception as e:
        error_msg = str(e)
        if progress_tracker:
            progress_tracker.complete_table(table_name, False)
        return (table_name, False, error_msg)


def download_all_tables(cstore_dir: Path, astore_dir: Path, days: int = 90, max_workers: int = 32,
                        batch_size: int = 10000, progress_interval: int = 100000):
    """
    Download all CSTORE and ASTORE tables to CSV files in parallel.
    Optimized for maximum download speed on modern hardware.
    
    Args:
        cstore_dir: Directory to save CSTORE CSV files
        astore_dir: Directory to save ASTORE CSV files
        days: Number of days to look back for audit data
        max_workers: Maximum number of parallel download threads (default: 32 for I/O-bound operations)
        batch_size: Number of rows to fetch per batch (default: 10000)
        progress_interval: Report progress every N rows (default: 100000)
    """
    ensure_directory(cstore_dir)
    ensure_directory(astore_dir)
    
    print(f"Downloading tables to:", file=sys.stderr)
    print(f"  CSTORE: {cstore_dir}", file=sys.stderr)
    print(f"  ASTORE: {astore_dir}", file=sys.stderr)
    print(f"Looking back {days} days for ASTORE data", file=sys.stderr)
    print(f"Using {max_workers} parallel workers (optimized for I/O-bound operations)", file=sys.stderr)
    print(f"Batch size: {batch_size:,} rows, Progress updates every {progress_interval:,} rows", file=sys.stderr)
    
    summary = {
        'cstore': {'success': [], 'failed': []},
        'astore': {'success': [], 'failed': []}
    }
    
    # Use a single connection for discovery
    with get_connection() as conn:
        # ============================================
        # Discover all tables in both schemas
        # ============================================
        print("\n" + "="*60, file=sys.stderr)
        print("Discovering all tables in schemas", file=sys.stderr)
        print("="*60, file=sys.stderr)
        
        # Get all CSTORE tables
        print("  Discovering CSTORE_C11_PROD tables...", file=sys.stderr)
        cstore_tables = get_all_tables_in_schema(conn, 'CSTORE_C11_PROD')
        print(f"  Found {len(cstore_tables)} tables in CSTORE_C11_PROD", file=sys.stderr)
        
        # Get all ASTORE tables
        print("  Discovering ASTORE_C11_PROD tables...", file=sys.stderr)
        astore_tables = get_all_tables_in_schema(conn, 'ASTORE_C11_PROD')
        print(f"  Found {len(astore_tables)} tables in ASTORE_C11_PROD", file=sys.stderr)
        
        # Check which ASTORE tables have timestamp columns for date filtering
        astore_tables_with_timestamp = {}
        for table_name in astore_tables:
            if table_has_timestamp_column(conn, 'ASTORE_C11_PROD', table_name):
                astore_tables_with_timestamp[table_name] = True
    
    # ============================================
    # Build list of download tasks
    # ============================================
    download_tasks = []
    
    # Tables to exclude from download
    excluded_tables = {'CMDATA', 'CMOBJPROPS5'}
    
    # CSTORE Tables - download all tables (no date filtering)
    for table_name in cstore_tables:
        # Skip excluded tables
        if table_name in excluded_tables:
            print(f"  Skipping excluded table: {table_name}", file=sys.stderr)
            continue
        
        download_tasks.append((
            'CSTORE_C11_PROD', 
            table_name, 
            cstore_dir / f"{table_name}.csv",
            f"CSTORE: {table_name}", 
            "", 
            None, 
            'cstore'
        ))
    
    # ASTORE Tables - download all tables with date filtering where applicable
    for table_name in astore_tables:
        if table_name in astore_tables_with_timestamp:
            # Apply date filter for tables with timestamp column
            where_clause = "COGIPF_LOCALTIMESTAMP >= SYSDATE - :days"
            description = f"ASTORE: {table_name} (last {days} days)"
            params = {'days': days}
        else:
            # No date filter for tables without timestamp column
            where_clause = ""
            description = f"ASTORE: {table_name}"
            params = None
        
        download_tasks.append((
            'ASTORE_C11_PROD', 
            table_name, 
            astore_dir / f"{table_name}.csv",
            description, 
            where_clause, 
            params, 
            'astore'
        ))
    
    # ============================================
    # Execute downloads in parallel
    # ============================================
    print("\n" + "="*60, file=sys.stderr)
    print(f"Downloading {len(download_tasks)} tables in parallel", file=sys.stderr)
    print("="*60, file=sys.stderr)
    print()  # Empty line for progress display
    
    # Create progress tracker
    progress_tracker = ProgressTracker(len(download_tasks))
    progress_tracker.start_display()
    
    # Use a lock for thread-safe summary updates
    summary_lock = Lock()
    
    try:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Submit all tasks
            future_to_task = {}
            for schema, table_name, output_path, description, where_clause, params, store_type in download_tasks:
                future = executor.submit(
                    download_table_with_connection,
                    schema, table_name, output_path, description, where_clause, params,
                    batch_size, progress_interval, progress_tracker
                )
                future_to_task[future] = (table_name, store_type)
            
            # Process completed downloads
            for future in as_completed(future_to_task):
                table_name, store_type = future_to_task[future]
                try:
                    result_table_name, success, error_msg = future.result()
                    with summary_lock:
                        if success:
                            summary[store_type]['success'].append(result_table_name)
                        else:
                            summary[store_type]['failed'].append(result_table_name)
                            if error_msg:
                                print(f"\n  ✗ Failed: {table_name} - {error_msg}", file=sys.stderr)
                except Exception as e:
                    with summary_lock:
                        summary[store_type]['failed'].append(table_name)
                    print(f"\n  ✗ Exception for {table_name}: {e}", file=sys.stderr)
    finally:
        # Stop progress display and print final status
        progress_tracker.stop_display()
        print("\n", file=sys.stderr)  # New line after progress display
    
    # Print summary
    print("\n" + "="*60, file=sys.stderr)
    print("Download Summary", file=sys.stderr)
    print("="*60, file=sys.stderr)
    
    print(f"\nCSTORE Tables:", file=sys.stderr)
    print(f"  Successfully downloaded: {len(summary['cstore']['success'])}", file=sys.stderr)
    if summary['cstore']['success']:
        print(f"    {', '.join(summary['cstore']['success'])}", file=sys.stderr)
    if summary['cstore']['failed']:
        print(f"  Failed: {len(summary['cstore']['failed'])}", file=sys.stderr)
        print(f"    {', '.join(summary['cstore']['failed'])}", file=sys.stderr)
    
    print(f"\nASTORE Tables:", file=sys.stderr)
    print(f"  Successfully downloaded: {len(summary['astore']['success'])}", file=sys.stderr)
    if summary['astore']['success']:
        print(f"    {', '.join(summary['astore']['success'])}", file=sys.stderr)
    if summary['astore']['failed']:
        print(f"  Failed: {len(summary['astore']['failed'])}", file=sys.stderr)
        print(f"    {', '.join(summary['astore']['failed'])}", file=sys.stderr)
    
    print(f"\nAll files saved to:", file=sys.stderr)
    print(f"  CSTORE: {cstore_dir}", file=sys.stderr)
    print(f"  ASTORE: {astore_dir}", file=sys.stderr)


def main():
    """Main entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Download all CSTORE and ASTORE tables to CSV files'
    )
    parser.add_argument(
        '--cstore-dir', 
        default='data/cstore',
        help='Output directory for CSTORE CSV files (default: data/cstore)'
    )
    parser.add_argument(
        '--astore-dir',
        default='data/astore',
        help='Output directory for ASTORE CSV files (default: data/astore)'
    )
    parser.add_argument(
        '-d', '--days', 
        type=int, 
        default=90,
        help='Number of days to look back for audit data (default: 90)'
    )
    parser.add_argument(
        '--max-workers',
        type=int,
        default=32,
        help='Maximum number of parallel download threads (default: 32, optimized for I/O-bound operations)'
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
        default=100000,
        help='Report progress every N rows (default: 100000, set higher to reduce output overhead)'
    )
    
    args = parser.parse_args()
    
    cstore_dir = Path(args.cstore_dir)
    astore_dir = Path(args.astore_dir)
    
    try:
        download_all_tables(cstore_dir, astore_dir, args.days, args.max_workers,
                          args.batch_size, args.progress_interval)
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

