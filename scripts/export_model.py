"""Export DuckDB models/tables to CSV files.

This script allows you to:
1. List all available tables/views in the DuckDB database
2. Export any table/view to CSV using SELECT *
3. Clear all tables and views from the database
"""
import csv
import sys
import duckdb
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# Add scripts directory to path for imports
script_dir = Path(__file__).parent
sys.path.insert(0, str(script_dir))
from load_macros import load_macros


def list_tables(db_path: str = "data.duckdb"):
    """List all tables and views in the database, organized by schema.
    
    Args:
        db_path: Path to DuckDB database file
        
    Returns:
        Dictionary mapping schema names to lists of table/view names
    """
    conn = duckdb.connect(db_path)
    
    # Load macros (Python UDFs) in case we need to query views that use them
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    models_dir = project_root / "models"
    load_macros(models_dir, conn, verbose=False)
    
    # Get all schemas - try multiple methods
    schema_names = []
    try:
        schemas = conn.execute("SHOW SCHEMAS").fetchall()
        schema_names = [s[0] for s in schemas]
    except:
        # If SHOW SCHEMAS doesn't work, try information_schema
        try:
            schemas = conn.execute("SELECT DISTINCT table_schema FROM information_schema.tables").fetchall()
            schema_names = [s[0] for s in schemas]
        except:
            # Fallback: try common schema names
            schema_names = ["main", "base", "stg", "int", "mart"]
    
    # Get tables/views from each schema
    tables_by_schema = {}
    for schema in schema_names:
        try:
            tables = conn.execute(f"SHOW TABLES FROM {schema}").fetchall()
            if tables:
                tables_by_schema[schema] = [table[0] for table in tables]
        except:
            # Try information_schema as fallback
            try:
                result = conn.execute(f"""
                    SELECT table_name 
                    FROM information_schema.tables 
                    WHERE table_schema = '{schema}'
                """).fetchall()
                if result:
                    tables_by_schema[schema] = [row[0] for row in result]
            except:
                pass
    
    conn.close()
    return tables_by_schema


def export_to_csv(table_name: str, output_path: Path, db_path: str = "data.duckdb", schema: str = None, verbose: bool = True, limit: int = None):
    """Export a table/view to CSV file.
    
    Args:
        table_name: Name of the table/view to export (can include schema, e.g., "stg.stg_objects")
        output_path: Path to output CSV file
        db_path: Path to DuckDB database file
        schema: Optional schema name (if table_name doesn't include schema)
        verbose: If True, print progress messages (default: True)
        limit: Optional limit on number of rows to export (default: None for full export)
        
    Returns:
        Number of rows exported
    """
    conn = duckdb.connect(db_path)
    
    # Load macros (Python UDFs) before exporting
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    models_dir = project_root / "models"
    load_macros(models_dir, conn, verbose=False)
    
    try:
        # Check if table_name includes schema
        if '.' in table_name:
            schema, name = table_name.split('.', 1)
            full_name = table_name
        elif schema:
            full_name = f"{schema}.{table_name}"
        else:
            # Search all schemas for the table
            try:
                schemas = conn.execute("SHOW SCHEMAS").fetchall()
                schema_names = [s[0] for s in schemas]
            except:
                # Fallback: try information_schema or common schemas
                try:
                    schemas = conn.execute("SELECT DISTINCT table_schema FROM information_schema.tables").fetchall()
                    schema_names = [s[0] for s in schemas]
                except:
                    schema_names = ["main", "base", "stg", "int", "mart"]
            found = False
            for s in schema_names:
                try:
                    tables = [t[0] for t in conn.execute(f"SHOW TABLES FROM {s}").fetchall()]
                    if table_name in tables:
                        full_name = f"{s}.{table_name}"
                        found = True
                        break
                except:
                    pass
            if not found:
                # List all available tables for error message
                all_tables = []
                for s in schema_names:
                    try:
                        tables = conn.execute(f"SHOW TABLES FROM {s}").fetchall()
                        for t in tables:
                            all_tables.append(f"{s}.{t[0]}")
                    except:
                        pass
                raise ValueError(f"Table/view '{table_name}' not found. Available tables: {', '.join(all_tables)}")
        
        # Get column names first
        columns = [desc[0] for desc in conn.execute(f"SELECT * FROM {full_name} LIMIT 0").description]
        
        # Stream results in batches to avoid memory issues
        batch_size = 10000
        row_count = 0
        
        # Build query with optional limit
        query = f"SELECT * FROM {full_name}"
        if limit is not None:
            query += f" LIMIT {limit}"
        
        with open(output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(columns)  # Write header
            
            # Stream results in batches
            cursor = conn.execute(query)
            while True:
                batch = cursor.fetchmany(batch_size)
                if not batch:
                    break
                writer.writerows(batch)
                row_count += len(batch)
                if verbose and row_count % 50000 == 0:
                    print(f"  ... exported {row_count:,} rows so far...", end='\r')
        
        if verbose:
            if row_count == 0:
                print(f"⚠ Table '{table_name}' is empty")
            else:
                print(f"✓ Exported {row_count:,} rows from '{full_name}' to {output_path}")
        
        return row_count
        
    except Exception as e:
        print(f"✗ Error exporting '{table_name}': {e}")
        raise
    finally:
        conn.close()


def export_all_models(db_path: str = "data.duckdb", output_base_dir: Path = None, limit: int = 50, num_workers: int = 8):
    """Export all models/tables from all schemas to organized CSV files.
    
    Exports are organized by schema (base/main schemas are skipped):
    - output/stg/ - staging models
    - output/int/ - intermediate models
    - output/mart/ - marts models
    
    Args:
        db_path: Path to DuckDB database file
        output_base_dir: Base directory for exports (default: project_root/output)
        limit: Limit number of rows to export per table (default: 500, set to None for full export)
        num_workers: Number of parallel workers to use (default: 8)
        
    Returns:
        Dictionary mapping schema names to counts of exported tables
    """
    from pathlib import Path
    
    # Set up output directory
    if output_base_dir is None:
        script_dir = Path(__file__).parent
        project_root = script_dir.parent
        output_base_dir = project_root / "output"
    else:
        output_base_dir = Path(output_base_dir)
    
    # Load macros once before exporting all tables
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    models_dir = project_root / "models"
    conn = duckdb.connect(db_path)
    try:
        load_macros(models_dir, conn, verbose=False)
    finally:
        conn.close()
    
    # Get all tables by schema
    tables_by_schema = list_tables(db_path)
    
    if not tables_by_schema:
        print("⚠ No tables found to export")
        return {}
    
    # Schema mapping: map database schema names to output directory names
    schema_mapping = {
        'base': 'base',
        'main': 'base',  # main schema also goes to base
        'stg': 'stg',
        'staging': 'stg',
        'int': 'int',
        'intermediate': 'int',
        'mart': 'mart',
        'marts': 'mart'
    }
    
    export_counts = {}
    total_exported = 0
    total_failed = 0
    
    print(f"\n📦 Exporting all models to {output_base_dir}/")
    print("=" * 80)
    print("  (Skipping base/main schemas - only exporting stg/int/mart)")
    if limit is not None:
        print(f"  (Limited to {limit:,} rows per table - use --no-limit for full export)")
    else:
        print("  (Exporting all rows - no limit)")
    print()
    
    # Schemas to skip (base tables)
    skip_schemas = {'base', 'main'}
    
    # Collect all export tasks
    export_tasks = []
    for schema in sorted(tables_by_schema.keys()):
        # Skip base schemas
        if schema in skip_schemas:
            continue
        # Determine output directory for this schema
        output_schema_dir = schema_mapping.get(schema, schema)
        output_dir = output_base_dir / output_schema_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        
        tables = tables_by_schema[schema]
        for table in sorted(tables):
            full_table_name = f"{schema}.{table}"
            output_path = output_dir / f"{table}.csv"
            export_tasks.append((schema, table, full_table_name, output_path, output_schema_dir))
    
    # Track results by schema
    schema_results = {}
    for schema in sorted(tables_by_schema.keys()):
        if schema not in skip_schemas:
            schema_results[schema] = {'exported': 0, 'failed': 0, 'total': len(tables_by_schema[schema])}
    
    print(f"\n  Exporting {len(export_tasks)} tables in parallel with {num_workers} workers")
    
    # Execute all exports in parallel
    with ThreadPoolExecutor(max_workers=num_workers) as executor:
        # Submit all tasks
        future_to_task = {
            executor.submit(export_to_csv, full_table_name, output_path, db_path, schema, False, limit): 
            (schema, table, full_table_name, output_path, output_schema_dir)
            for schema, table, full_table_name, output_path, output_schema_dir in export_tasks
        }
        
        # Process completed tasks
        for future in as_completed(future_to_task):
            schema, table, full_table_name, output_path, output_schema_dir = future_to_task[future]
            try:
                row_count = future.result()
                limit_text = f" (limited to {limit:,})" if limit else ""
                print(f"    ✓ {schema}.{table} ({row_count:,} rows{limit_text})")
                schema_results[schema]['exported'] += 1
                total_exported += 1
            except Exception as e:
                print(f"    ✗ Failed to export {full_table_name}: {e}")
                schema_results[schema]['failed'] += 1
                total_failed += 1
    
    # Build export_counts from schema_results
    for schema, results in schema_results.items():
        export_counts[schema] = results
        output_schema_dir = schema_mapping.get(schema, schema)
        if results['exported'] > 0:
            print(f"\n  ✓ Exported {results['exported']}/{results['total']} tables from {schema} → output/{output_schema_dir}/")
        if results['failed'] > 0:
            print(f"  ✗ Failed to export {results['failed']} tables from {schema}")
    
    # Summary
    print("\n" + "=" * 80)
    print(f"📊 Export Summary:")
    print(f"   Total exported: {total_exported} tables")
    if total_failed > 0:
        print(f"   Total failed: {total_failed} tables")
    print(f"   Output directory: {output_base_dir}/")
    print("=" * 80)
    
    return export_counts


def clear_schemas(db_path: str = "data.duckdb", schemas: list = None, force: bool = True):
    """Drop all tables and views from specified schemas.
    
    Args:
        db_path: Path to DuckDB database file
        schemas: List of schema names to clear (default: ['stg', 'int', 'mart'])
        force: If True, skip confirmation prompt (default: True)
        
    Returns:
        Number of tables/views dropped
    """
    if schemas is None:
        schemas = ['stg', 'int', 'mart']
    
    conn = duckdb.connect(db_path)
    
    try:
        all_tables = []
        for schema in schemas:
            try:
                tables = conn.execute(f"SHOW TABLES FROM {schema}").fetchall()
                for table in tables:
                    all_tables.append((schema, table[0]))
            except:
                # Schema might not exist, that's okay
                pass
        
        if not all_tables:
            print(f"✓ Schemas {', '.join(schemas)} are already empty")
            return 0
        
        # Show what will be dropped
        print(f"⚠ Will drop {len(all_tables)} table(s)/view(s) from schemas {', '.join(schemas)}:")
        for schema, table in sorted(all_tables):
            print(f"  • {schema}.{table}")
        
        # Confirmation
        if not force:
            response = input(f"\n⚠ Are you sure you want to drop all tables/views from {', '.join(schemas)}? (yes/no): ")
            if response.lower() not in ['yes', 'y']:
                print("✗ Cancelled")
                return 0
        
        # Drop each table/view
        dropped_count = 0
        for schema, table_name in all_tables:
            try:
                full_name = f"{schema}.{table_name}"
                # Try DROP TABLE first, then DROP VIEW if that fails
                try:
                    conn.execute(f"DROP TABLE IF EXISTS {full_name}")
                except:
                    conn.execute(f"DROP VIEW IF EXISTS {full_name}")
                dropped_count += 1
            except Exception as e:
                print(f"  ⚠ Warning: Could not drop {schema}.{table_name}: {e}")
        
        print(f"✓ Dropped {dropped_count} table(s)/view(s) from schemas {', '.join(schemas)}")
        return dropped_count
        
    except Exception as e:
        print(f"✗ Error clearing schemas: {e}")
        raise
    finally:
        conn.close()


def clear_database(db_path: str = "data.duckdb", force: bool = False):
    """Drop all tables and views from the database.
    
    Args:
        db_path: Path to DuckDB database file
        force: If True, skip confirmation prompt
        
    Returns:
        Number of tables/views dropped
    """
    conn = duckdb.connect(db_path)
    
    try:
        # Get all tables and views
        tables = conn.execute("SHOW TABLES").fetchall()
        table_names = [table[0] for table in tables]
        
        if not table_names:
            print("✓ Database is already empty")
            return 0
        
        # Show what will be dropped
        print(f"⚠ Will drop {len(table_names)} table(s)/view(s):")
        for table in sorted(table_names):
            print(f"  • {table}")
        
        # Confirmation
        if not force:
            response = input("\n⚠ Are you sure you want to drop all tables/views? (yes/no): ")
            if response.lower() not in ['yes', 'y']:
                print("✗ Cancelled")
                return 0
        
        # Drop each table/view
        dropped_count = 0
        for table_name in table_names:
            try:
                # Try DROP TABLE first, then DROP VIEW if that fails
                try:
                    conn.execute(f"DROP TABLE IF EXISTS {table_name}")
                except:
                    conn.execute(f"DROP VIEW IF EXISTS {table_name}")
                dropped_count += 1
            except Exception as e:
                print(f"  ⚠ Warning: Could not drop {table_name}: {e}")
        
        print(f"\n✓ Dropped {dropped_count} table(s)/view(s)")
        return dropped_count
        
    except Exception as e:
        print(f"✗ Error clearing database: {e}")
        raise
    finally:
        conn.close()


def main():
    """Main function with CLI interface."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Export DuckDB models/tables to CSV",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # List all available tables/views (organized by schema)
  python3 scripts/export_model.py list
  
  # Export a specific model to CSV (with schema)
  python3 scripts/export_model.py export mart.dim_reports
  
  # Export using just table name (will search all schemas)
  python3 scripts/export_model.py export dim_reports
  
  # Export to a specific location
  python3 scripts/export_model.py export stg.stg_objects --output output/stg_objects.csv
  
  # Export all models organized by schema (limited to 50 rows per table by default)
  python3 scripts/export_model.py export-all
  
  # Export all models with full data (no limit)
  python3 scripts/export_model.py export-all --no-limit
  
  # Export all models to a custom directory with custom limit
  python3 scripts/export_model.py export-all --output-dir /path/to/exports --limit 1000
  
  # Clear all tables/views (with confirmation)
  python3 scripts/export_model.py clear
  
  # Clear all tables/views without confirmation
  python3 scripts/export_model.py clear --force
        """
    )
    
    parser.add_argument(
        'command',
        choices=['list', 'export', 'export-all', 'clear', 'clear-schemas'],
        help='Command to execute: list tables, export to CSV, export all models, clear database, or clear specific schemas'
    )
    
    parser.add_argument(
        'table_name',
        nargs='?',
        help='Name of the table/view to export (required for export command)'
    )
    
    parser.add_argument(
        '--db',
        default='data.duckdb',
        help='Path to DuckDB database file (default: data.duckdb)'
    )
    
    parser.add_argument(
        '--output', '-o',
        help='Output CSV file path (default: output/{table_name}.csv)'
    )
    
    parser.add_argument(
        '--output-dir',
        help='Base output directory for export-all command (default: output/)'
    )
    
    parser.add_argument(
        '--limit',
        type=int,
        default=50,
        help='Limit number of rows to export per table (default: 50, use 0 or --no-limit for full export)'
    )
    
    parser.add_argument(
        '--no-limit',
        action='store_true',
        help='Export all rows (no limit) - overrides --limit'
    )
    
    parser.add_argument(
        '--workers',
        type=int,
        default=8,
        help='Number of parallel workers to use for export-all (default: 8)'
    )
    
    parser.add_argument(
        '--force', '-f',
        action='store_true',
        help='Skip confirmation prompt (for clear command)'
    )
    
    args = parser.parse_args()
    
    # Set up paths
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    
    if args.command == 'list':
        print("📋 Available tables/views in database:\n")
        tables_by_schema = list_tables(args.db)
        
        if not tables_by_schema:
            print("  (no tables found)")
        else:
            for schema in sorted(tables_by_schema.keys()):
                print(f"  Schema: {schema}")
                for table in sorted(tables_by_schema[schema]):
                    # Try to get row count
                    try:
                        conn = duckdb.connect(args.db)
                        count = conn.execute(f"SELECT COUNT(*) FROM {schema}.{table}").fetchone()[0]
                        conn.close()
                        print(f"    • {schema}.{table:30s} ({count:,} rows)")
                    except:
                        print(f"    • {schema}.{table}")
                print()
        
        print()
    
    elif args.command == 'export':
        if not args.table_name:
            print("✗ Error: table_name is required for export command")
            print("  Usage: python3 scripts/export_model.py export <table_name>")
            sys.exit(1)
        
        # Determine output path
        if args.output:
            output_path = Path(args.output)
            # Ensure parent directory exists
            output_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            # Default to output/{table_name}.csv
            # Strip schema prefix if present (e.g., "stg.table_name" -> "table_name")
            table_name_for_file = args.table_name.split('.')[-1] if '.' in args.table_name else args.table_name
            output_dir = project_root / "output"
            output_dir.mkdir(parents=True, exist_ok=True)
            output_path = output_dir / f"{table_name_for_file}.csv"
        
        # Export the table
        try:
            export_to_csv(args.table_name, output_path, args.db)
        except Exception as e:
            print(f"✗ Failed to export: {e}")
            sys.exit(1)
    
    elif args.command == 'export-all':
        output_dir = None
        if args.output_dir:
            output_dir = Path(args.output_dir)
        
        # Determine limit: None if --no-limit, otherwise use --limit (default 500)
        limit = None if args.no_limit else args.limit
        
        try:
            export_all_models(args.db, output_dir, limit=limit, num_workers=args.workers)
        except Exception as e:
            print(f"✗ Failed to export all models: {e}")
            sys.exit(1)
    
    elif args.command == 'clear-schemas':
        schemas = ['stg', 'int', 'mart']
        try:
            clear_schemas(args.db, schemas, force=args.force)
        except Exception as e:
            print(f"✗ Failed to clear schemas: {e}")
            sys.exit(1)
    
    elif args.command == 'clear':
        try:
            clear_database(args.db, force=args.force)
        except Exception as e:
            print(f"✗ Failed to clear database: {e}")
            sys.exit(1)


if __name__ == "__main__":
    main()

