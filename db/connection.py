"""
Oracle database connection handler.

This module provides a connection handler for Oracle databases using credentials
from environment variables loaded from a .env file.
"""

import os
import oracledb
from dotenv import load_dotenv
from contextlib import contextmanager
from typing import Optional


class OracleConnectionError(Exception):
    """Custom exception for Oracle connection errors."""
    pass


def load_db_config() -> dict:
    """
    Load database configuration from environment variables.
    
    Returns:
        dict: Dictionary containing database connection parameters
        
    Raises:
        OracleConnectionError: If required environment variables are missing
    """
    load_dotenv()
    
    required_vars = [
        'ORACLE_USERNAME',
        'ORACLE_PASSWORD',
        'ORACLE_HOST',
        'ORACLE_PORT',
        'ORACLE_SERVICE_NAME'
    ]
    
    config = {}
    missing_vars = []
    
    for var in required_vars:
        value = os.getenv(var)
        if not value:
            missing_vars.append(var)
        else:
            # Remove ORACLE_ prefix and convert to lowercase for config dict
            key = var.replace('ORACLE_', '').lower()
            config[key] = value
    
    if missing_vars:
        raise OracleConnectionError(
            f"Missing required environment variables: {', '.join(missing_vars)}\n"
            f"Please ensure these are set in your .env file."
        )
    
    return config


@contextmanager
def get_connection():
    """
    Context manager for Oracle database connections.
    
    Yields:
        oracledb.Connection: Oracle database connection
        
    Raises:
        OracleConnectionError: If connection cannot be established
    """
    config = load_db_config()
    
    try:
        # Build DSN (Data Source Name)
        dsn = oracledb.makedsn(
            host=config['host'],
            port=int(config['port']),
            service_name=config['service_name']
        )
        
        # Create connection
        connection = oracledb.connect(
            user=config['username'],
            password=config['password'],
            dsn=dsn
        )
        
        yield connection
        
    except oracledb.Error as e:
        error_obj, = e.args
        raise OracleConnectionError(
            f"Failed to connect to Oracle database: {error_obj.message}\n"
            f"Error code: {error_obj.code}"
        ) from e
    except Exception as e:
        raise OracleConnectionError(
            f"Unexpected error while connecting to database: {str(e)}"
        ) from e
    finally:
        if 'connection' in locals():
            connection.close()


def execute_query(connection: oracledb.Connection, query: str, params: Optional[dict] = None) -> list:
    """
    Execute a SQL query and return results.
    
    Args:
        connection: Oracle database connection
        query: SQL query string
        params: Optional dictionary of query parameters
        
    Returns:
        list: List of tuples containing query results
        
    Raises:
        OracleConnectionError: If query execution fails
    """
    try:
        cursor = connection.cursor()
        
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)
        
        results = cursor.fetchall()
        cursor.close()
        
        return results
        
    except oracledb.Error as e:
        error_obj, = e.args
        raise OracleConnectionError(
            f"Query execution failed: {error_obj.message}\n"
            f"Error code: {error_obj.code}\n"
            f"Query: {query[:200]}..."
        ) from e
    except Exception as e:
        raise OracleConnectionError(
            f"Unexpected error during query execution: {str(e)}\n"
            f"Query: {query[:200]}..."
        ) from e


def get_column_names(connection: oracledb.Connection, query: str) -> list:
    """
    Get column names from a query without executing it fully.
    
    Args:
        connection: Oracle database connection
        query: SQL query string
        
    Returns:
        list: List of column names
    """
    try:
        cursor = connection.cursor()
        cursor.execute(query)
        column_names = [desc[0] for desc in cursor.description]
        cursor.close()
        return column_names
    except Exception:
        return []



