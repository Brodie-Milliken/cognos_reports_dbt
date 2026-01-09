"""Shared module for loading DuckDB macros (SQL and Python UDFs).

This module provides functions to load macros from the models/macros/ directory
and register them with DuckDB connections. Macros can be SQL macros or Python
functions that are registered as User-Defined Functions (UDFs).
"""
import sys
import importlib.util
import inspect
from pathlib import Path
from typing import Tuple


def load_python_macro(macro_file: Path, conn) -> Tuple[bool, str]:
    """Load a Python macro file and register its functions as DuckDB UDFs.
    
    Args:
        macro_file: Path to Python macro file
        conn: DuckDB connection
        
    Returns:
        Tuple of (success: bool, message: str)
    """
    try:
        # Create a unique module name based on the file path
        module_name = f"macro_{macro_file.stem}"
        
        # Load the module
        spec = importlib.util.spec_from_file_location(module_name, macro_file)
        if spec is None or spec.loader is None:
            return False, f"Could not load module spec from {macro_file}"
        
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        
        # Discover and register functions
        registered_count = 0
        for name in dir(module):
            obj = getattr(module, name)
            # Register callable objects that are functions (not classes, modules, etc.)
            if (callable(obj) and 
                not name.startswith('_') and 
                inspect.isfunction(obj)):  # Check if it's a function
                try:
                    # Register as DuckDB UDF
                    conn.create_function(name, obj)
                    registered_count += 1
                except Exception as e:
                    # Some functions might not be suitable for UDF registration
                    # (e.g., they might have unsupported parameter types)
                    continue
        
        if registered_count == 0:
            return False, "No functions found to register"
        
        return True, f"Registered {registered_count} function(s)"
        
    except Exception as e:
        return False, f"Error: {e}"


def load_macros(models_dir: Path, conn, verbose: bool = True):
    """Load all macros (SQL and Python) from models/macros/ directory.
    
    Supports both:
    - SQL macros (`.sql` files): Executed directly as SQL
    - Python macros (`.py` files): Functions registered as DuckDB UDFs
    
    Args:
        models_dir: Path to models directory
        conn: DuckDB connection
        verbose: If True, print progress messages (default: True)
    """
    macros_dir = models_dir / "macros"
    if not macros_dir.exists():
        return
    
    # Load SQL macros first (for backward compatibility)
    sql_macro_files = sorted(macros_dir.glob("*.sql"))
    python_macro_files = sorted(macros_dir.glob("*.py"))
    
    if not sql_macro_files and not python_macro_files:
        return
    
    if verbose:
        print("\n📦 Loading macros:")
    
    # Load SQL macros
    for macro_file in sql_macro_files:
        if verbose:
            print(f"  → {macro_file.name} (SQL)")
        try:
            with open(macro_file) as f:
                macro_sql = f.read()
            # Execute macro SQL to create macros in the database
            conn.execute(macro_sql)
            if verbose:
                print(f"    ✓ Loaded")
        except Exception as e:
            if verbose:
                print(f"    ✗ Error loading {macro_file.name}: {e}")
    
    # Load Python macros
    for macro_file in python_macro_files:
        if verbose:
            print(f"  → {macro_file.name} (Python)")
        success, message = load_python_macro(macro_file, conn)
        if verbose:
            if success:
                print(f"    ✓ {message}")
            else:
                print(f"    ✗ {message}")



