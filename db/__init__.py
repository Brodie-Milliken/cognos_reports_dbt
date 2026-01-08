"""
Database connection module for Oracle database access.
"""

from db.connection import (
    get_connection,
    execute_query,
    get_column_names,
    load_db_config,
    OracleConnectionError
)

__all__ = [
    'get_connection',
    'execute_query',
    'get_column_names',
    'load_db_config',
    'OracleConnectionError'
]



