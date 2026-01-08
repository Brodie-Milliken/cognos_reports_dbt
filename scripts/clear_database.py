"""Clear all tables and views from DuckDB database.

This script drops all tables and views from the specified DuckDB database.
Useful for resetting the database before reloading data or running models.
"""
import duckdb
import sys
import argparse


def clear_database(db_path: str = "data.duckdb", force: bool = False, include_base: bool = False):
    """Drop all tables and views from specified schemas.
    
    By default, only clears stg, int, and mart schemas (not base).
    Use include_base=True to also clear base schema.
    
    Args:
        db_path: Path to DuckDB database file
        force: If True, skip confirmation prompt
        include_base: If True, also clear base schema (default: False)
        
    Returns:
        Number of tables/views dropped
    """
    conn = duckdb.connect(db_path)
    
    try:
        # Determine which schemas to clear
        schemas_to_clear = ["stg", "int", "mart"]
        if include_base:
            schemas_to_clear.append("base")
            # Also check main schema as it might contain base tables
            schemas_to_clear.append("main")
        
        # Get all tables and views from specified schemas
        all_objects = []
        for schema in schemas_to_clear:
            try:
                # Try to get tables/views in this schema directly
                # DuckDB might not support SHOW SCHEMAS, so we'll try SHOW TABLES FROM schema
                try:
                    tables = conn.execute(f"SHOW TABLES FROM {schema}").fetchall()
                    for table in tables:
                        all_objects.append((schema, table[0]))
                except Exception as schema_error:
                    # Schema might not exist or have no tables - that's okay
                    # Only warn if it's not a "does not exist" type error
                    if "does not exist" not in str(schema_error).lower():
                        # Try alternative: query information_schema
                        try:
                            result = conn.execute(f"""
                                SELECT table_name 
                                FROM information_schema.tables 
                                WHERE table_schema = '{schema}'
                            """).fetchall()
                            for row in result:
                                all_objects.append((schema, row[0]))
                        except:
                            pass
            except Exception as e:
                # Silently skip if schema doesn't exist
                pass
        
        if not all_objects:
            schemas_str = ", ".join(schemas_to_clear)
            print(f"✓ Schemas ({schemas_str}) are already empty")
            return 0
        
        # Show what will be dropped
        schemas_str = ", ".join(schemas_to_clear)
        print(f"⚠ Will drop {len(all_objects)} table(s)/view(s) from schema(s): {schemas_str}")
        for schema, obj_name in sorted(all_objects):
            print(f"  • {schema}.{obj_name}")
        
        # Confirmation
        if not force:
            base_warning = " (including base schema)" if include_base else " (base schema will be preserved)"
            response = input(f"\n⚠ Are you sure you want to drop all tables/views{base_warning}? (yes/no): ")
            if response.lower() not in ['yes', 'y']:
                print("✗ Cancelled")
                return 0
        
        # Drop each table/view
        dropped_count = 0
        for schema, obj_name in all_objects:
            try:
                # Try DROP TABLE first, then DROP VIEW if that fails
                try:
                    conn.execute(f"DROP TABLE IF EXISTS {schema}.{obj_name}")
                except:
                    conn.execute(f"DROP VIEW IF EXISTS {schema}.{obj_name}")
                dropped_count += 1
            except Exception as e:
                print(f"  ⚠ Warning: Could not drop {schema}.{obj_name}: {e}")
        
        schemas_str = ", ".join(schemas_to_clear)
        print(f"\n✓ Dropped {dropped_count} table(s)/view(s) from schema(s): {schemas_str}")
        return dropped_count
        
    except Exception as e:
        print(f"✗ Error clearing database: {e}")
        raise
    finally:
        conn.close()


def main():
    """Main function with CLI interface."""
    parser = argparse.ArgumentParser(
        description="Clear tables and views from DuckDB database schemas",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
By default, only clears stg, int, and mart schemas (preserves base schema).
Use --include-base to also clear base schema.

Examples:
  # Clear stg/int/mart schemas with confirmation prompt
  python3 scripts/clear_database.py
  
  # Clear stg/int/mart schemas without confirmation
  python3 scripts/clear_database.py --force
  
  # Clear all schemas including base
  python3 scripts/clear_database.py --include-base
  
  # Clear a specific database file
  python3 scripts/clear_database.py --db my_database.duckdb
        """
    )
    
    parser.add_argument(
        '--db',
        default='data.duckdb',
        help='Path to DuckDB database file (default: data.duckdb)'
    )
    
    parser.add_argument(
        '--force', '-f',
        action='store_true',
        help='Skip confirmation prompt'
    )
    
    parser.add_argument(
        '--include-base',
        action='store_true',
        help='Also clear base schema (default: base schema is preserved)'
    )
    
    args = parser.parse_args()
    
    try:
        clear_database(args.db, force=args.force, include_base=args.include_base)
    except Exception as e:
        print(f"✗ Failed to clear database: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()

