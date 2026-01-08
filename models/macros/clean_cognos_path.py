"""DuckDB UDF macros for cleaning Cognos XML-like paths.

This module provides Python functions that are registered as DuckDB User-Defined Functions (UDFs).
These functions can be called directly from SQL queries.

Functions:
    clean_cognos_path_single_pass: Performs one pass of XML attribute cleaning
    clean_cognos_path: Cleans and formats Cognos XML-like paths for display
"""
import re
import html
from typing import Optional


def clean_cognos_path_single_pass(path: Optional[str]) -> Optional[str]:
    """Performs one pass of XML attribute cleaning.
    
    Handles all patterns with both single and double quotes in a single pass.
    Also handles HTML entities like &apos; (apostrophe) and &quot; (quote).
    
    Patterns handled:
    - package, folder, report, analysis, reportView, interactiveReport,
      jobDefinition, agentDefinition, reportVersion, output, page, model
    - Both single quotes ('...') and double quotes ("...")
    - HTML entities: &apos; (apostrophe), &quot; (quote), &amp; (ampersand)
    
    Args:
        path: Path string that may contain XML-like attributes
        
    Returns:
        Path with one pass of cleaning applied, or None if input is None/empty
    """
    if not path or not isinstance(path, str):
        return path
    
    # Decode HTML entities first (e.g., &apos; -> ', &quot; -> ", &amp; -> &)
    cleaned = html.unescape(path)
    
    # Patterns to extract (in order of specificity - more specific patterns first)
    patterns = [
        'package',
        'folder', 
        'interactiveReport',  # More specific than 'report'
        'report',
        'analysis',
        'reportView',
        'jobDefinition',
        'agentDefinition',
        'agentState',  # Handle agentState[@name='...'] patterns
        'query',  # Handle query[@name='...'] patterns
        'reportVersion',
        'output',
        'page',
        'model'  # Generic pattern, comes last
    ]
    
    # Apply all replacements in one pass
    for pattern in patterns:
        # Handle single quotes: pattern[@name='X'] -> X
        cleaned = re.sub(
            rf"{pattern}\[@name='([^']+)'\]",
            r'\1',
            cleaned
        )
        # Handle double quotes: pattern[@name="X"] -> X
        cleaned = re.sub(
            rf'{pattern}\[@name="([^"]+)"\]',
            r'\1',
            cleaned
        )
    
    return cleaned


def clean_cognos_path(path: Optional[str]) -> Optional[str]:
    """Clean and format Cognos XML-like paths for display.
    
    Replicates the clean_path_for_display function from clean_cognos_paths.py
    
    Handles:
    - Decodes HTML entities (e.g., &apos; → ', &quot; → ")
    - Extracts XML attributes (folder[@name='X'] → X) for multiple patterns
    - Converts /content/ prefix → "Team Content > "
    - Converts CAMID(...)/folder prefix → "My Folders > "
    - Replaces / with " > " for display paths
    - Handles nested patterns by iteratively calling clean_cognos_path_single_pass
      up to 10 times while @ symbols exist
    
    Args:
        path: Raw path (may be XML-like or already cleaned)
        
    Returns:
        Formatted display path, or None if input is None/empty
    """
    if not path or not isinstance(path, str):
        return None
    
    # Decode HTML entities first (handled in clean_cognos_path_single_pass, but also do it here
    # to check path prefixes correctly)
    decoded_path = html.unescape(path)
    
    # Check for /content/ prefix BEFORE cleaning (to preserve it for removal)
    is_content_path = decoded_path.startswith('/content/')
    is_camid_path = decoded_path.startswith('CAMID(') and '/folder' in decoded_path
    
    # Clean XML attributes iteratively (up to 10 passes for deeply nested paths)
    # Note: clean_cognos_path_single_pass will also decode HTML entities, but we've
    # already done it here, so it's safe to pass the decoded path
    cleaned = decoded_path
    for _ in range(10):
        previous = cleaned
        cleaned = clean_cognos_path_single_pass(cleaned)
        # Stop if no more @ symbols (no more XML attributes to clean)
        if '@' not in cleaned or cleaned == previous:
            break
    
    def smart_replace_slashes(path_str: str) -> str:
        """Replace path separators (/) with ' > ' but preserve '/' in folder names.
        
        After XML cleaning, folder names with '/' in them will have been extracted
        as-is. When we split on '/', we need to rejoin parts that look like they
        belong to the same folder name (e.g., "RVP " and " DM Reporting").
        """
        if not path_str:
            return path_str
        
        # Split on '/' to get path components
        parts = path_str.split('/')
        result_parts = []
        i = 0
        
        while i < len(parts):
            current = parts[i]
            
            # Check if this part ends with a space and next part starts with a space
            # This indicates a folder name that was split (e.g., "RVP " + " DM Reporting")
            if (i + 1 < len(parts) and 
                current and current.endswith(' ') and 
                parts[i + 1] and parts[i + 1].startswith(' ')):
                # Rejoin them with '/' to preserve the original folder name
                result_parts.append(current + '/' + parts[i + 1])
                i += 2
            else:
                # Regular path component
                if current:  # Skip empty strings from leading/trailing slashes
                    result_parts.append(current)
                i += 1
        
        # Join with ' > ' separator
        return ' > '.join(result_parts)
    
    # Handle /content/ prefix
    if is_content_path and cleaned.startswith('/content/'):
        # Remove /content/ prefix (9 chars: /content/)
        path_part = cleaned[9:]
        # Use smart replacement to preserve folder names with '/'
        display_path = smart_replace_slashes(path_part)
        return f'Team Content > {display_path}'
    elif is_content_path:
        # Path was cleaned but /content/ was removed, try to extract from original
        # This shouldn't happen, but handle it
        if cleaned.startswith('content/'):
            path_part = cleaned[8:]  # Remove 'content/'
            display_path = smart_replace_slashes(path_part)
            return f'Team Content > {display_path}'
    
    # Handle CAMID(...)/folder prefix
    if is_camid_path and '/folder' in cleaned:
        # Find position of /folder and extract from there
        folder_pos = cleaned.find('/folder')
        if folder_pos > 0:
            path_part = cleaned[folder_pos + 1:]  # +1 to include the /
            display_path = smart_replace_slashes(path_part)
            return f'My Folders > {display_path}'
    
    # Handle already-processed paths with CAMID("...") > prefix
    # Pattern: CAMID("...") > My Folders > ... or CAMID(""...""") > (with escaped quotes)
    # Match CAMID( followed by anything up to ) > 
    camid_pattern = r'^CAMID\([^)]+\)\s*>\s*'
    if re.match(camid_pattern, cleaned):
        # Remove the CAMID("...") > or CAMID(""..."") > prefix
        cleaned = re.sub(camid_pattern, '', cleaned)
    
    # For other paths, use smart replacement
    return smart_replace_slashes(cleaned)

