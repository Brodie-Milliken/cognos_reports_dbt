"""Load all CSV files into DuckDB base tables.

This script scans data/astore/ and data/cstore/ directories,
loads each CSV file into a DuckDB table with the same name as the CSV file
(without the .csv extension). Tables are overwritten on each run.
"""
import duckdb
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm


def load_single_csv(csv_file: Path, db_path: str):
    """Load a single CSV file into DuckDB.
    
    Args:
        csv_file: Path to CSV file to load
        db_path: Path to DuckDB database file
        
    Returns:
        Tuple of (success: bool, message: str, table_name: str)
    """
    # Create a new connection for this thread (DuckDB supports multiple connections)
    conn = duckdb.connect(db_path)
    table_name = csv_file.stem  # Filename without .csv extension
    csv_path = str(csv_file.absolute())
    
    try:
        # Escape single quotes in path for SQL
        csv_path_escaped = csv_path.replace("'", "''")
        
        # Special handling for CMOBJPROPS7 - load with CMID as VARCHAR and filter invalid rows
        if table_name == 'CMOBJPROPS7':
            try:
                # First load into a temp table, then filter and cast CMID to VARCHAR
                conn.execute(f"""
                    CREATE OR REPLACE TABLE base.{table_name}_temp AS 
                    SELECT * FROM read_csv_auto(
                        '{csv_path_escaped}',
                        parallel=false,
                        max_line_size=100000000,
                        ignore_errors=true,
                        null_padding=true,
                        strict_mode=false
                    )
                """)
                
                # Now create the final table with CMID as VARCHAR and filtered rows
                # Get all column names dynamically
                columns = conn.execute(f"DESCRIBE base.{table_name}_temp").fetchall()
                col_names = [col[0] for col in columns]
                
                # Build SELECT with CMID cast to VARCHAR
                select_parts = []
                for col in col_names:
                    if col == 'CMID':
                        select_parts.append("CAST(CMID AS VARCHAR) AS CMID")
                    else:
                        select_parts.append(col)
                
                select_clause = ", ".join(select_parts)
                
                conn.execute(f"""
                    CREATE OR REPLACE TABLE base.{table_name} AS 
                    SELECT {select_clause}
                    FROM base.{table_name}_temp
                    WHERE CMID IS NOT NULL
                      AND TRIM(CMID) != ''
                      AND CMID NOT LIKE '%<%'  -- Exclude XML-like content
                      AND LENGTH(TRIM(CMID)) < 50  -- Exclude very long values (likely corrupted)
                """)
                
                # Drop temp table
                conn.execute(f"DROP TABLE IF EXISTS base.{table_name}_temp")
                
                conn.close()
                return (True, f"✓ Loaded {csv_file.name} (with CMID as VARCHAR, filtered)", table_name)
            except Exception as e:
                # Clean up temp table if it exists
                try:
                    conn.execute(f"DROP TABLE IF EXISTS base.{table_name}_temp")
                except:
                    pass
                conn.close()
                return (False, f"✗ Error loading {csv_file.name}: {e}", table_name)
        
        # Try with standard settings first
        try:
            conn.execute(f"""
                CREATE OR REPLACE TABLE base.{table_name} AS 
                SELECT * FROM read_csv_auto('{csv_path_escaped}')
            """)
            conn.close()
            return (True, f"✓ Loaded {csv_file.name}", table_name)
        except Exception as e:
            error_str = str(e).lower()
            
            # Check if it's a parallel scanner error (can happen with null_padding and quoted newlines)
            is_parallel_error = 'parallel' in error_str and ('null_padding' in error_str or 'quoted new lines' in error_str)
            
            # Check if it's a line size or parsing error
            is_size_error = 'line size' in error_str or 'parsing' in error_str or 'dialect' in error_str
            
            # If parallel scanner error, try with parallel disabled first
            if is_parallel_error:
                try:
                    conn.execute(f"""
                        CREATE OR REPLACE TABLE base.{table_name} AS 
                        SELECT * FROM read_csv_auto(
                            '{csv_path_escaped}',
                            parallel=false,
                            max_line_size=100000000,
                            ignore_errors=true,
                            null_padding=true,
                            strict_mode=false
                        )
                    """)
                    conn.close()
                    return (True, f"✓ Loaded {csv_file.name} (with parallel disabled)", table_name)
                except Exception as e2:
                    conn.close()
                    return (False, f"✗ Error loading {csv_file.name} (even with parallel disabled): {e2}", table_name)
            
            # If it's a line size or parsing error, try with relaxed settings
            elif is_size_error:
                try:
                    conn.execute(f"""
                        CREATE OR REPLACE TABLE base.{table_name} AS 
                        SELECT * FROM read_csv_auto(
                            '{csv_path_escaped}',
                            max_line_size=10000000,
                            ignore_errors=true,
                            null_padding=true,
                            strict_mode=false
                        )
                    """)
                    conn.close()
                    return (True, f"✓ Loaded {csv_file.name} (with relaxed settings)", table_name)
                except Exception as e2:
                    error_str2 = str(e2).lower()
                    # If relaxed settings also fail with parallel error, disable parallel
                    if 'parallel' in error_str2 and ('null_padding' in error_str2 or 'quoted new lines' in error_str2):
                        try:
                            conn.execute(f"""
                                CREATE OR REPLACE TABLE base.{table_name} AS 
                                SELECT * FROM read_csv_auto(
                                    '{csv_path_escaped}',
                                    parallel=false,
                                    max_line_size=100000000,
                                    ignore_errors=true,
                                    null_padding=true,
                                    strict_mode=false
                                )
                            """)
                            conn.close()
                            return (True, f"✓ Loaded {csv_file.name} (with parallel disabled)", table_name)
                        except Exception as e3:
                            conn.close()
                            return (False, f"✗ Error loading {csv_file.name} (even with parallel disabled): {e3}", table_name)
                    else:
                        conn.close()
                        return (False, f"✗ Error loading {csv_file.name} (even with relaxed settings): {e2}", table_name)
            else:
                # Unknown error - re-raise to be caught by outer handler
                raise
                
    except Exception as e:
        conn.close()
        return (False, f"✗ Error loading {csv_file.name}: {e}", table_name)


def load_csvs_to_duckdb(data_dir: Path, db_path: str = "data.duckdb", num_workers: int = 8):
    """Load all CSV files from data directory into DuckDB.
    
    Args:
        data_dir: Path to data directory containing astore/ and cstore/ subdirectories
        db_path: Path to DuckDB database file
        num_workers: Number of parallel workers to use (default: 8)
    """
    # Connect to DuckDB to create schema
    conn = duckdb.connect(db_path)
    
    # Create base schema if it doesn't exist
    conn.execute("CREATE SCHEMA IF NOT EXISTS base")
    conn.close()
    
    # Find all CSV files
    # Only process astore and cstore directories, explicitly exclude admin_console and source_data
    csv_files = []
    excluded_dirs = ['admin_console', 'source_data']
    for subdir in ['astore', 'cstore']:
        subdir_path = data_dir / subdir
        if subdir_path.exists():
            for csv_file in subdir_path.glob("*.csv"):
                # Double-check: exclude any files in admin_console or source_data directories
                if 'admin_console' not in str(csv_file) and 'source_data' not in str(csv_file):
                    csv_files.append(csv_file)
    
    print(f"Found {len(csv_files)} CSV files to load")
    
    # Use specified number of workers, but cap at number of files
    max_workers = min(num_workers, len(csv_files))
    
    print(f"Using {max_workers} workers")
    
    # Load CSVs in parallel
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # Submit all tasks
        future_to_file = {
            executor.submit(load_single_csv, csv_file, db_path): csv_file
            for csv_file in csv_files
        }
        
        # Process completed tasks with progress bar
        loaded_tables = []
        with tqdm(total=len(csv_files), desc="Loading CSVs") as pbar:
            for future in as_completed(future_to_file):
                csv_file = future_to_file[future]
                try:
                    success, message, table_name = future.result()
                    if not success:
                        print(f"  {message}")
                    else:
                        loaded_tables.append(table_name)
                    pbar.update(1)
                except Exception as e:
                    print(f"  ✗ Error loading {csv_file.name}: {e}")
                    pbar.update(1)
    
    # Verify loaded tables
    conn = duckdb.connect(db_path)
    result = conn.execute("SHOW TABLES FROM base").fetchall()
    conn.close()
    
    print(f"\n✓ Loaded {len(result)} tables into base schema: {db_path}")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Load CSV files into DuckDB')
    parser.add_argument(
        '--workers',
        type=int,
        default=8,
        help='Number of parallel workers to use (default: 8)'
    )
    parser.add_argument(
        '--db-path',
        type=str,
        default='data.duckdb',
        help='Path to DuckDB database file (default: data.duckdb)'
    )
    
    args = parser.parse_args()
    
    data_dir = Path(__file__).parent.parent / "data"
    load_csvs_to_duckdb(data_dir, args.db_path, args.workers)


