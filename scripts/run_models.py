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
from collections import defaultdict, deque


def detect_staging_dependencies(staging_dir: Path) -> dict:
    """Detect dependencies between staging models by parsing SQL files.
    
    Parses each SQL file to find references to other staging views:
    - FROM stg_* or FROM stg.stg_*
    - JOIN stg_* or JOIN stg.stg_*
    - References in CTEs and subqueries
    
    Args:
        staging_dir: Path to models/staging directory
        
    Returns:
        Dictionary mapping model name (without .sql) -> set of dependency names
    """
    dependencies = {}
    sql_files = list(staging_dir.glob("*.sql"))
    
    # Get all valid staging model names for validation
    valid_model_names = {f.stem for f in sql_files}
    
    for sql_file in sql_files:
        model_name = sql_file.stem  # e.g., "stg_job_steps"
        deps = set()
        
        try:
            with open(sql_file, 'r') as f:
                sql_content = f.read()
            
            # Pattern to match staging view references in FROM/JOIN clauses
            # Matches: FROM stg_*, FROM stg.stg_*, JOIN stg_*, etc.
            # Also handles WITH clauses: WITH cte AS (SELECT ... FROM stg_*)
            from_join_pattern = re.compile(
                r'\b(?:FROM|JOIN|INNER\s+JOIN|LEFT\s+JOIN|RIGHT\s+JOIN|FULL\s+JOIN|CROSS\s+JOIN|,\s*)\s*(?:stg\.)?(stg_\w+)',
                re.IGNORECASE
            )
            
            # Find all FROM/JOIN references
            for match in from_join_pattern.finditer(sql_content):
                dep_name = match.group(1)
                # Only include if it's a different model and exists as a file
                if dep_name != model_name and dep_name in valid_model_names:
                    deps.add(dep_name)
            
            # Also check for references in CTE definitions (WITH ... AS (SELECT ... FROM stg_*))
            # This pattern looks for stg_* that appears after FROM/JOIN keywords
            # We'll use a simpler approach: look for stg_* that's not the current model
            # and appears in contexts that suggest it's a table/view reference
            
            # Pattern for standalone stg_* references (in case they're used in CTEs)
            # We'll be conservative and only match if it's clearly a table reference
            standalone_pattern = re.compile(r'\b(stg_\w+)\b', re.IGNORECASE)
            
            for match in standalone_pattern.finditer(sql_content):
                dep_name = match.group(1)
                if dep_name != model_name and dep_name in valid_model_names:
                    # Check context to see if it's likely a table/view reference
                    start_pos = match.start()
                    end_pos = match.end()
                    
                    # Get surrounding context
                    context_start = max(0, start_pos - 30)
                    context_end = min(len(sql_content), end_pos + 10)
                    context = sql_content[context_start:context_end].upper()
                    
                    # Check if it appears after FROM, JOIN, or in a WITH clause
                    # Also check if it's followed by keywords that suggest it's a table
                    if any(keyword in context for keyword in ['FROM', 'JOIN', 'WITH', 'AS (', 'SELECT']):
                        # Additional check: make sure it's not in a comment or string
                        before_match = sql_content[max(0, start_pos-2):start_pos]
                        if not (before_match.strip().endswith('--') or before_match.strip().endswith('/*')):
                            deps.add(dep_name)
            
            dependencies[model_name] = deps
            
        except Exception as e:
            print(f"    ⚠ Warning: Could not parse {sql_file.name} for dependencies: {e}")
            dependencies[model_name] = set()
    
    return dependencies


def topological_sort_models(sql_files: list, dependencies: dict) -> list:
    """Topologically sort models into batches based on dependencies.
    
    Uses Kahn's algorithm to group models into batches where:
    - Batch N contains models whose dependencies are all in batches < N
    - Models within a batch have no dependencies on each other
    
    Args:
        sql_files: List of Path objects for SQL files
        dependencies: Dictionary mapping model name -> set of dependency names
        
    Returns:
        List of batches, where each batch is a list of Path objects
        
    Raises:
        ValueError: If circular dependencies are detected
    """
    # Map file paths to model names
    model_name_to_file = {f.stem: f for f in sql_files}
    
    # Build in-degree count (number of dependencies not yet processed)
    in_degree = {model: len(deps) for model, deps in dependencies.items()}
    
    # Build reverse dependency graph (what depends on this model)
    reverse_deps = defaultdict(set)
    for model, deps in dependencies.items():
        for dep in deps:
            if dep in model_name_to_file:  # Only include if dependency exists
                reverse_deps[dep].add(model)
    
    # Check for missing dependencies
    all_model_names = set(model_name_to_file.keys())
    for model, deps in dependencies.items():
        missing = deps - all_model_names
        if missing:
            print(f"    ⚠ Warning: {model} references missing dependencies: {', '.join(missing)}")
    
    # Initialize queue with models that have no dependencies
    queue = deque([model for model, degree in in_degree.items() if degree == 0])
    
    batches = []
    processed = set()
    
    while queue or any(degree > 0 for degree in in_degree.values()):
        # Current batch: all models with no remaining dependencies
        current_batch = []
        next_batch_queue = deque()  # Models that become available during this batch
        
        # Process all models currently in queue (they have no dependencies)
        while queue:
            model = queue.popleft()
            if model not in model_name_to_file:
                continue  # Skip if file doesn't exist
            
            current_batch.append(model_name_to_file[model])
            processed.add(model)
            
            # Decrease in-degree for models that depend on this one
            for dependent in reverse_deps[model]:
                if dependent in in_degree:
                    in_degree[dependent] -= 1
                    if in_degree[dependent] == 0 and dependent not in processed:
                        # Add to next batch queue, not current queue
                        next_batch_queue.append(dependent)
        
        if current_batch:
            batches.append(current_batch)
            # Move next batch models to queue for next iteration
            queue = next_batch_queue
        else:
            # If queue is empty but there are still unprocessed models, we have a cycle
            remaining = [model for model, degree in in_degree.items() 
                         if degree > 0 and model not in processed]
            if remaining:
                # Try to find the cycle for better error message
                cycle = _find_cycle(remaining[0], dependencies, set())
                raise ValueError(
                    f"Circular dependency detected: {' -> '.join(cycle)} -> {cycle[0]}"
                )
            break
    
    return batches


def _find_cycle(start_model: str, dependencies: dict, visited: set, path: list = None) -> list:
    """Helper function to find a cycle in the dependency graph."""
    if path is None:
        path = []
    
    if start_model in path:
        # Found a cycle
        cycle_start = path.index(start_model)
        return path[cycle_start:] + [start_model]
    
    if start_model in visited:
        return []
    
    visited.add(start_model)
    path.append(start_model)
    
    for dep in dependencies.get(start_model, set()):
        cycle = _find_cycle(dep, dependencies, visited, path)
        if cycle:
            return cycle
    
    path.pop()
    return []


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
                      'CMREFNOORD2', 'CMREFORD2', 'CMREFNOORD1', 'CMREFORD1', 'CMCLASSES', 'CMVIEWED', 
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
        
        # For staging models, use dependency-based batching
        if level == "staging" and len(sql_files) > 1:
            try:
                # Detect dependencies
                dependencies = detect_staging_dependencies(level_dir)
                
                # Topologically sort into batches
                batches = topological_sort_models(sql_files, dependencies)
                
                # Run each batch sequentially, models within batch in parallel
                for batch_num, batch in enumerate(batches, 1):
                    # Get dependency info for this batch
                    batch_model_names = [f.stem for f in batch]
                    batch_deps = []
                    for model_name in batch_model_names:
                        deps = dependencies.get(model_name, set())
                        # Filter to only include dependencies that exist as files
                        existing_deps = [d for d in deps if (level_dir / f"{d}.sql").exists()]
                        if existing_deps:
                            batch_deps.extend(existing_deps)
                    
                    if batch_deps:
                        deps_str = ", ".join(sorted(set(batch_deps)))
                        print(f"  → Batch {batch_num} ({len(batch)} model{'s' if len(batch) > 1 else ''}, depends on: {deps_str}):")
                    else:
                        print(f"  → Batch {batch_num} ({len(batch)} model{'s' if len(batch) > 1 else ''}, no dependencies):")
                    
                    # Run all models in this batch in parallel
                    with ThreadPoolExecutor(max_workers=num_threads) as executor:
                        future_to_file = {
                            executor.submit(run_single_model, sql_file, db_path, schema_name, level, base_schema, models_dir): sql_file
                            for sql_file in batch
                        }
                        
                        # Process completed tasks
                        for future in as_completed(future_to_file):
                            sql_file = future_to_file[future]
                            try:
                                success, message = future.result()
                                print(f"    {message}")
                            except Exception as e:
                                print(f"    ✗ {sql_file.name} error: {e}")
                
            except ValueError as e:
                # Circular dependency error
                print(f"    ✗ Error: {e}")
                print(f"    Cannot proceed with staging models due to circular dependencies.")
                continue
            except Exception as e:
                # Other errors in dependency detection/sorting
                print(f"    ⚠ Warning: Error in dependency detection: {e}")
                print(f"    Falling back to parallel execution without batching...")
                # Fall back to original parallel execution
                print(f"  → Running {len(sql_files)} models in parallel with {num_threads} workers")
                with ThreadPoolExecutor(max_workers=num_threads) as executor:
                    future_to_file = {
                        executor.submit(run_single_model, sql_file, db_path, schema_name, level, base_schema, models_dir): sql_file
                        for sql_file in sql_files
                    }
                    
                    for future in as_completed(future_to_file):
                        sql_file = future_to_file[future]
                        try:
                            success, message = future.result()
                            print(f"    {message}")
                        except Exception as e:
                            print(f"    ✗ {sql_file.name} error: {e}")
        else:
            # For non-staging levels or single file, use original logic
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


