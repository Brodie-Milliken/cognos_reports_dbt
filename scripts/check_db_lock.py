#!/usr/bin/env python3
"""Check and help resolve DuckDB lock issues."""
import sys
import duckdb
from pathlib import Path

def check_lock(db_path: str = "data.duckdb"):
    """Check if database is locked and provide guidance."""
    print(f"Checking database lock for: {db_path}")
    print()
    
    # Try to connect
    try:
        conn = duckdb.connect(db_path)
        print("✓ Database is not locked - connection successful!")
        conn.close()
        return True
    except Exception as e:
        error_msg = str(e)
        print(f"✗ Database is locked: {error_msg}")
        print()
        
        if "PID" in error_msg:
            # Extract PID from error message
            import re
            pid_match = re.search(r'PID (\d+)', error_msg)
            if pid_match:
                pid = pid_match.group(1)
                print(f"Process holding lock: PID {pid}")
                print()
                print("To resolve:")
                print(f"  1. Check if process is still running:")
                print(f"     ps -p {pid}")
                print()
                print(f"  2. If it exists, kill it:")
                print(f"     kill {pid}")
                print()
                print(f"  3. If it doesn't exist, wait a few minutes for the lock to timeout")
                print(f"     or restart your terminal/IDE")
        
        return False

if __name__ == "__main__":
    db_path = sys.argv[1] if len(sys.argv) > 1 else "data.duckdb"
    check_lock(db_path)






