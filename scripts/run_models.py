"""Run SQL models in order: staging → intermediate → marts.

Executes SQL files from models/ directory in the specified order.
Each SQL file should create views or tables using CREATE OR REPLACE.
Models are created in their respective schemas: stg, int, mart.
"""
import duckdb
import re
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# Add scripts directory to path for imports
script_dir = Path(__file__).parent
sys.path.insert(0, str(script_dir))
from load_macros import load_macros


def run_stg_report_runs_by_user_parallel(conn, db_path: str, num_threads: int = 8):
    """
    Run stg_report_runs_by_user model in parallel by processing data in chunks.
    Each thread processes a different hash partition of the data.
    """
    print(f"  → Running in parallel with {num_threads} threads...")
    
    # First, create temporary tables for each partition's results
    schema_name = "stg"
    view_name = "stg_report_runs_by_user"
    
    # Drop the view if it exists (we'll recreate it at the end)
    try:
        conn.execute(f"DROP VIEW IF EXISTS {schema_name}.{view_name}")
    except:
        pass
    
    # Create temporary table to hold all results
    temp_table = f"{schema_name}.{view_name}_temp"
    conn.execute(f"""
        CREATE OR REPLACE TABLE {temp_table} AS
        SELECT 
            report_name,
            report_path,
            username
        FROM (
            SELECT 
                CASE 
                    WHEN r.COGIPF_REPORTNAME LIKE 'report[@name=%' THEN
                        REGEXP_REPLACE(r.COGIPF_REPORTNAME, 'report\\[@name=''([^'']+)''\\]', '\\1')
                    WHEN r.COGIPF_REPORTNAME LIKE 'folder[@name=%' THEN
                        REGEXP_REPLACE(r.COGIPF_REPORTNAME, 'folder\\[@name=''([^'']+)''\\]', '\\1')
                    WHEN r.COGIPF_REPORTNAME LIKE 'package[@name=%' THEN
                        REGEXP_REPLACE(r.COGIPF_REPORTNAME, 'package\\[@name=''([^'']+)''\\]', '\\1')
                    ELSE r.COGIPF_REPORTNAME
                END AS report_name,
                TRIM(
                    CASE 
                        WHEN r.COGIPF_REPORTPATH LIKE '/content/%' THEN
                            'Team Content > ' || 
                            REGEXP_REPLACE(
                                REGEXP_REPLACE(
                                    REGEXP_REPLACE(
                                        REGEXP_REPLACE(
                                            REGEXP_REPLACE(
                                                REGEXP_REPLACE(
                                                    REGEXP_REPLACE(
                                                        REGEXP_REPLACE(
                                                            REGEXP_REPLACE(
                                                                SUBSTRING(r.COGIPF_REPORTPATH FROM 10),
                                                                'package\\[@name=''([^'']+)''\\]', '\\1'
                                                            ),
                                                            'folder\\[@name=''([^'']+)''\\]', '\\1'
                                                        ),
                                                        'report\\[@name=''([^'']+)''\\]', '\\1'
                                                    ),
                                                    'package\\[@name=''([^'']+)''\\]', '\\1'
                                                ),
                                                'folder\\[@name=''([^'']+)''\\]', '\\1'
                                            ),
                                            'report\\[@name=''([^'']+)''\\]', '\\1'
                                        ),
                                        'package\\[@name=''([^'']+)''\\]', '\\1'
                                    ),
                                    'folder\\[@name=''([^'']+)''\\]', '\\1'
                                ),
                                '/', ' > '
                            )
                        WHEN r.COGIPF_REPORTPATH LIKE 'CAMID(%' AND POSITION('/folder' IN r.COGIPF_REPORTPATH) > 0 THEN
                            'My Folders > ' ||
                            REGEXP_REPLACE(
                                REGEXP_REPLACE(
                                    REGEXP_REPLACE(
                                        REGEXP_REPLACE(
                                            REGEXP_REPLACE(
                                                REGEXP_REPLACE(
                                                    SUBSTRING(r.COGIPF_REPORTPATH FROM POSITION('/folder' IN r.COGIPF_REPORTPATH) + 1),
                                                    'folder\\[@name=''([^'']+)''\\]', '\\1'
                                                ),
                                                'report\\[@name=''([^'']+)''\\]', '\\1'
                                            ),
                                            'folder\\[@name=''([^'']+)''\\]', '\\1'
                                        ),
                                        'report\\[@name=''([^'']+)''\\]', '\\1'
                                    ),
                                    'folder\\[@name=''([^'']+)''\\]', '\\1'
                                ),
                                '/', ' > '
                            )
                        ELSE r.COGIPF_REPORTPATH
                    END
                ) AS report_path,
                u.COGIPF_USERNAME AS username
            FROM COGIPF_RUNREPORT r
            LEFT JOIN COGIPF_USERLOGON u 
                ON r.COGIPF_SESSIONID = u.COGIPF_SESSIONID
            WHERE r.COGIPF_REPORTNAME IS NOT NULL 
              AND r.COGIPF_REPORTNAME != ''
            
            UNION ALL
            
            SELECT 
                TRIM(Name) AS report_name,
                TRIM(REGEXP_REPLACE(Path, ' +$', '')) AS report_path,
                TRIM("Run by") AS username
            FROM read_csv_auto('data/admin_console/run_jobs_team_content.csv', header=true)
            WHERE Path IS NOT NULL 
              AND Path != ''
              AND Name IS NOT NULL
              AND Name != ''
        ) AS all_runs
        WHERE report_name IS NOT NULL
    """)
    
    # Now process in parallel by hash partition
    def process_partition(partition_id: int, total_partitions: int):
        """Process one partition of the data - store raw data for final aggregation."""
        partition_conn = duckdb.connect(db_path)
        try:
            # Store raw data for this partition (we'll aggregate at the end)
            partition_conn.execute(f"""
                CREATE OR REPLACE TABLE {temp_table}_part_{partition_id} AS
                SELECT 
                    report_name,
                    report_path,
                    username
                FROM {temp_table}
                WHERE ABS(HASH(report_name || report_path)) % {total_partitions} = {partition_id}
            """)
            return partition_id, True, None
        except Exception as e:
            return partition_id, False, str(e)
        finally:
            partition_conn.close()
    
    # Process partitions in parallel
    results = []
    with ThreadPoolExecutor(max_workers=num_threads) as executor:
        futures = {executor.submit(process_partition, i, num_threads): i 
                   for i in range(num_threads)}
        
        for future in as_completed(futures):
            partition_id, success, error = future.result()
            if success:
                results.append(partition_id)
            else:
                print(f"    ⚠ Partition {partition_id} error: {error}")
    
    # Combine all partitions and do final aggregation
    if results:
        # Union all partition tables
        partition_unions = " UNION ALL ".join([
            f"SELECT report_name, report_path, username FROM {temp_table}_part_{i}"
            for i in results
        ])
        
        conn.execute(f"""
            CREATE OR REPLACE VIEW {schema_name}.{view_name} AS
            SELECT 
                report_name,
                report_path,
                string_agg(DISTINCT username, ', ' ORDER BY username) AS users,
                COUNT(DISTINCT username) AS user_count,
                COUNT(*) AS total_run_count
            FROM (
                {partition_unions}
            )
            GROUP BY 
                report_name,
                report_path
            ORDER BY total_run_count DESC, report_name
        """)
        
        # Clean up temporary tables
        for i in results:
            try:
                conn.execute(f"DROP TABLE IF EXISTS {temp_table}_part_{i}")
            except:
                pass
        try:
            conn.execute(f"DROP TABLE IF EXISTS {temp_table}")
        except:
            pass
    
    print(f"    ✓ Completed (processed {len(results)} partitions)")




def run_single_model(sql_file: Path, db_path: str, schema_name: str, level: str, base_schema: str, models_dir: Path):
    """Run a single SQL model file.
    
    Args:
        sql_file: Path to SQL file
        db_path: Path to DuckDB database file
        schema_name: Schema name (stg, int, mart)
        level: Level name (staging, intermediate, marts)
        base_schema: Base schema name (base or main)
        models_dir: Path to models directory (for loading macros)
        
    Returns:
        Tuple of (success: bool, message: str)
    """
    # Create a new connection for this thread
    conn = duckdb.connect(db_path)
    
    try:
        # Load macros for this connection
        load_macros(models_dir, conn, verbose=False)
        
        with open(sql_file) as f:
            sql = f.read()
        
        # Set the schema context for this execution
        # Replace CREATE OR REPLACE VIEW/TABLE to include schema
        # Also update references to base schema tables
        modified_sql = sql
        
        # Replace references to base tables (add schema prefix if not already present)
        base_tables = ['CMOBJECTS', 'CMOBJNAMES', 'CMOBJNAMES_BASE', 'CMOBJPROPS6', 'CMOBJPROPS7', 
                      'CMREFNOORD2', 'CMREFORD2', 'CMCLASSES', 'CMVIEWED', 
                      'COGIPF_RUNJOB', 'COGIPF_RUNJOBSTEP', 'COGIPF_RUNREPORT', 'COGIPF_USERLOGON']
        for table in base_tables:
            # Replace table references that aren't schema-qualified
            pattern = rf'\b{table}\b'
            if f'base.{table}' not in modified_sql and \
               f'main.{table}' not in modified_sql and \
               f'stg.{table}' not in modified_sql and \
               f'int.{table}' not in modified_sql and \
               f'mart.{table}' not in modified_sql:
                modified_sql = re.sub(pattern, f'{base_schema}.{table}', modified_sql)
        
        # Replace CREATE OR REPLACE VIEW/TABLE to include schema
        if 'CREATE OR REPLACE VIEW' in modified_sql.upper():
            view_name = sql_file.stem  # e.g., stg_objects
            modified_sql = re.sub(
                r'CREATE OR REPLACE VIEW\s+(\w+)',
                f'CREATE OR REPLACE VIEW {schema_name}.\\1',
                modified_sql,
                flags=re.IGNORECASE
            )
        elif 'CREATE OR REPLACE TABLE' in modified_sql.upper():
            table_name = sql_file.stem
            modified_sql = re.sub(
                r'CREATE OR REPLACE TABLE\s+(\w+)',
                f'CREATE OR REPLACE TABLE {schema_name}.\\1',
                modified_sql,
                flags=re.IGNORECASE
            )
        
        # Update references to staging/intermediate views to include schema
        # stg_* views should be referenced as stg.stg_*
        if level == "intermediate":
            modified_sql = re.sub(r'\bstg_(\w+)\b', r'stg.stg_\1', modified_sql)
        elif level == "marts":
            modified_sql = re.sub(r'\bstg_(\w+)\b', r'stg.stg_\1', modified_sql)
            modified_sql = re.sub(r'\bint_(\w+)\b', r'int.int_\1', modified_sql)
        
        # Execute modified SQL
        conn.execute(modified_sql)
        return (True, f"✓ {sql_file.name} completed")
        
    except Exception as e:
        return (False, f"✗ {sql_file.name} error: {e}")
    finally:
        conn.close()


def run_models(models_dir: Path, db_path: str = "data.duckdb", num_threads: int = 8):
    """Execute SQL model files in order.
    
    Models are executed in parallel within each level (stg, int, mart),
    but levels are executed sequentially to respect dependencies.
    
    Args:
        models_dir: Path to models directory
        db_path: Path to DuckDB database file
        num_threads: Number of parallel workers to use (default: 8)
    """
    # Create a connection for setup tasks
    conn = duckdb.connect(db_path)
    
    # Load macros first before running models
    load_macros(models_dir, conn)
    
    # Create schemas if they don't exist
    conn.execute("CREATE SCHEMA IF NOT EXISTS stg")
    conn.execute("CREATE SCHEMA IF NOT EXISTS int")
    conn.execute("CREATE SCHEMA IF NOT EXISTS mart")
    
    # Determine base schema (base or main)
    base_schema = "base"
    try:
        # Check if base schema has any tables
        base_tables_check = conn.execute("SHOW TABLES FROM base").fetchall()
        if not base_tables_check:
            # Try main schema
            try:
                main_tables_check = conn.execute("SHOW TABLES FROM main").fetchall()
                if main_tables_check:
                    base_schema = "main"
            except:
                pass
    except:
        # base schema might not exist, try main
        try:
            main_tables_check = conn.execute("SHOW TABLES FROM main").fetchall()
            if main_tables_check:
                base_schema = "main"
        except:
            pass
    
    conn.close()
    
    # Map directory names to schema names
    level_to_schema = {
        "staging": "stg",
        "intermediate": "int",
        "marts": "mart"
    }
    
    # Define execution order
    levels = ["staging", "intermediate", "marts"]
    
    for level in levels:
        level_dir = models_dir / level
        if not level_dir.exists():
            print(f"⚠ Skipping {level}/ - directory not found")
            continue
        
        # Get all SQL files in alphabetical order
        sql_files = sorted(level_dir.glob("*.sql"))
        
        if not sql_files:
            print(f"⚠ No SQL files found in {level}/")
            continue
        
        schema_name = level_to_schema[level]
        print(f"\n📁 Running {level}/ models (schema: {schema_name}):")
        
        # Check if we should use the special parallel logic for stg_report_runs_by_user
        # For now, we'll run all models in parallel using ThreadPoolExecutor
        if len(sql_files) == 1:
            # Single file - run directly
            sql_file = sql_files[0]
            print(f"  → {sql_file.name}")
            success, message = run_single_model(sql_file, db_path, schema_name, level, base_schema, models_dir)
            print(f"    {message}")
        else:
            # Multiple files - run in parallel
            print(f"  → Running {len(sql_files)} models in parallel with {num_threads} workers")
            with ThreadPoolExecutor(max_workers=num_threads) as executor:
                # Submit all tasks
                future_to_file = {
                    executor.submit(run_single_model, sql_file, db_path, schema_name, level, base_schema, models_dir): sql_file
                    for sql_file in sql_files
                }
                
                # Process completed tasks
                for future in as_completed(future_to_file):
                    sql_file = future_to_file[future]
                    try:
                        success, message = future.result()
                        print(f"    {message}")
                    except Exception as e:
                        print(f"    ✗ {sql_file.name} error: {e}")
    
    print("\n✓ All models completed")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Run SQL models')
    parser.add_argument(
        '--num-threads',
        '--workers',
        type=int,
        default=8,
        dest='num_threads',
        help='Number of threads/workers for parallel processing (default: 8)'
    )
    parser.add_argument(
        '--db-path',
        type=str,
        default='data.duckdb',
        help='Path to DuckDB database file (default: data.duckdb)'
    )
    
    args = parser.parse_args()
    
    models_dir = Path(__file__).parent.parent / "models"
    run_models(models_dir, args.db_path, args.num_threads)


