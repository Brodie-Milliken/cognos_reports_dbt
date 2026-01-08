"""Clean Cognos XML-like paths in CSV files.

This script reads CSV files from source_data/ subdirectories, cleans XML-like paths
to readable format, and writes cleaned CSVs back to the parent directories.

Path cleaning includes:
- Extracting names from XML attributes: folder[@name='Name'] → Name
- Converting /content/ prefix → Team Content >
- Converting CAMID(...)/folder → My Folders >
- Replacing / with > for display paths
- Extracting item names from paths
"""
import csv
import os
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm


def extract_xml_name(text: str, pattern: str) -> str:
    """Extract name from XML-like attribute pattern.
    
    Args:
        text: Text containing XML-like pattern
        pattern: Pattern to match (e.g., 'folder', 'report', 'package')
        
    Returns:
        Extracted name or original text if no match
    """
    # Pattern: pattern[@name='Name'] -> Name
    regex = rf"{pattern}\[@name='([^']+)'\]"
    match = re.search(regex, text)
    if match:
        return match.group(1)
    return text


def clean_xml_path(path: str) -> str:
    """Clean XML-like path by extracting names from attributes.
    
    Applies multiple passes to handle nested patterns.
    
    Args:
        path: Path with XML-like syntax
        
    Returns:
        Path with names extracted from XML attributes
    """
    if not path or not isinstance(path, str):
        return path
    
    # Patterns to extract (in order of specificity)
    patterns = [
        'package',
        'folder', 
        'report',
        'analysis',
        'reportView',
        'jobDefinition',
        'agentDefinition',
        'reportVersion',
        'output',
        'page'
    ]
    
    # Apply replacements multiple times to catch all nested patterns
    cleaned = path
    for _ in range(10):  # Multiple passes for deeply nested paths
        previous = cleaned
        for pattern in patterns:
            # Replace pattern[@name='X'] with X
            cleaned = re.sub(
                rf"{pattern}\[@name='([^']+)'\]",
                r'\1',
                cleaned
            )
            # Handle escaped quotes in names (e.g., folder[@name="Jobs Jim's Team"])
            cleaned = re.sub(
                rf"{pattern}\[@name=\"([^\"]+)\"\]",
                r'\1',
                cleaned
            )
        # Stop if no more changes
        if cleaned == previous:
            break
    
    return cleaned


def clean_path_for_display(path: str) -> str:
    """Clean and format path for display.
    
    Args:
        path: Raw path (may be XML-like or already cleaned)
        
    Returns:
        Formatted display path
    """
    if not path or not isinstance(path, str):
        return path
    
    # Check for /content/ prefix BEFORE cleaning (to preserve it for removal)
    is_content_path = path.startswith('/content/')
    is_camid_path = path.startswith('CAMID(') and '/folder' in path
    
    # Clean XML attributes
    cleaned = clean_xml_path(path)
    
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
    
    # For other paths, use smart replacement
    return smart_replace_slashes(cleaned)


def extract_item_name(path: str) -> str:
    """Extract item name from path.
    
    Args:
        path: Path (may be XML-like or cleaned)
        
    Returns:
        Extracted item name or original path
    """
    if not path or not isinstance(path, str):
        return path
    
    # Patterns to try (in order)
    patterns = [
        r".*report\[@name='([^']+)'\].*",
        r".*analysis\[@name='([^']+)'\].*",
        r".*reportView\[@name='([^']+)'\].*",
        r".*jobDefinition\[@name='([^']+)'\].*",
        r".*agentDefinition\[@name='([^']+)'\].*",
        r".*package\[@name='([^']+)'\].*",
    ]
    
    for pattern in patterns:
        match = re.match(pattern, path)
        if match:
            return match.group(1)
    
    # If no match, try cleaned path (extract last component)
    cleaned = clean_xml_path(path)
    if '/' in cleaned:
        return cleaned.split('/')[-1]
    
    return cleaned if cleaned else path


def clean_report_name(name: str) -> str:
    """Clean report name from XML-like format.
    
    Args:
        name: Report name (may be XML-like)
        
    Returns:
        Cleaned name
    """
    if not name or not isinstance(name, str):
        return name
    
    # Try to extract from all known patterns (same as clean_xml_path but for single items)
    patterns = [
        'package',
        'folder', 
        'report',
        'analysis',
        'reportView',
        'interactiveReport',
        'jobDefinition',
        'agentDefinition',
        'reportVersion',
        'output',
        'page'
    ]
    
    # Try each pattern with single quotes
    for pattern in patterns:
        regex = rf"{pattern}\[@name='([^']+)'\]"
        match = re.search(regex, name)
        if match:
            return match.group(1)
        # Also try double quotes
        regex = rf'{pattern}\[@name="([^"]+)"\]'
        match = re.search(regex, name)
        if match:
            return match.group(1)
    
    return name


def process_csv_file(source_path: Path, output_path: Path):
    """Process a single CSV file, cleaning path columns.
    
    Args:
        source_path: Path to source CSV file
        output_path: Path to write cleaned CSV file
        
    Returns:
        Tuple of (success: bool, message: str, row_count: int)
    """
    # Columns that need cleaning
    path_columns = {
        'COGIPF_JOBPATH': ['COGIPF_JOBPATH_CLEANED', 'COGIPF_JOBPATH_DISPLAY', 'COGIPF_JOBPATH_ITEM_NAME'],
        'COGIPF_JOBSTEPPATH': ['COGIPF_JOBSTEPPATH_CLEANED', 'COGIPF_JOBSTEPPATH_DISPLAY', 'COGIPF_JOBSTEPPATH_ITEM_NAME'],
        'COGIPF_REPORTPATH': ['COGIPF_REPORTPATH_CLEANED', 'COGIPF_REPORTPATH_DISPLAY', 'COGIPF_REPORTPATH_ITEM_NAME'],
        'COGIPF_REPORTNAME': ['COGIPF_REPORTNAME_CLEANED'],
    }
    
    try:
        # Read source CSV
        rows = []
        with open(source_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            
            if not fieldnames:
                return (False, f"⚠ No headers found in {source_path.name}", 0)
            
            # Determine which columns to clean
            columns_to_clean = {col: path_columns[col] for col in path_columns if col in fieldnames}
            
            if not columns_to_clean:
                # Just copy the file
                with open(output_path, 'w', encoding='utf-8', newline='') as out_f:
                    writer = csv.DictWriter(out_f, fieldnames=fieldnames)
                    writer.writeheader()
                    for row in reader:
                        writer.writerow(row)
                return (True, f"⚠ No path columns found in {source_path.name}, copied as-is", 0)
            
            # Add new columns to fieldnames
            new_fieldnames = list(fieldnames)
            for original_col, new_cols in columns_to_clean.items():
                for new_col in new_cols:
                    if new_col not in new_fieldnames:
                        new_fieldnames.append(new_col)
            
            # Process rows
            for row in reader:
                # Clean each path column
                for original_col, new_cols in columns_to_clean.items():
                    original_value = row.get(original_col, '')
                    
                    if original_col == 'COGIPF_REPORTNAME':
                        # For report names, just clean the name
                        row[new_cols[0]] = clean_report_name(original_value)
                    else:
                        # For paths, create cleaned, display, and item_name versions
                        if len(new_cols) >= 1:
                            row[new_cols[0]] = clean_xml_path(original_value)  # CLEANED
                        if len(new_cols) >= 2:
                            row[new_cols[1]] = clean_path_for_display(original_value)  # DISPLAY
                        if len(new_cols) >= 3:
                            row[new_cols[2]] = extract_item_name(original_value)  # ITEM_NAME
                
                rows.append(row)
        
        # Write cleaned CSV
        with open(output_path, 'w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=new_fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        
        return (True, f"✓ Cleaned {len(rows)} rows", len(rows))
    except Exception as e:
        return (False, f"✗ Error processing {source_path.name}: {e}", 0)


def main():
    """Main function to clean all CSVs in source_data directories."""
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    data_dir = project_root / "data"
    
    # Process astore and cstore directories
    for subdir in ['astore', 'cstore']:
        source_data_dir = data_dir / subdir / "source_data"
        output_dir = data_dir / subdir
        
        if not source_data_dir.exists():
            print(f"⚠ {source_data_dir} does not exist, skipping")
            continue
        
        # Find all CSV files in source_data
        csv_files = list(source_data_dir.glob("*.csv"))
        
        if not csv_files:
            print(f"⚠ No CSV files found in {source_data_dir}")
            continue
        
        # Use one worker per file, but cap at 10 max workers
        max_workers = min(len(csv_files), 10)
        # Allow override via environment variable
        if 'CLEAN_WORKERS' in os.environ:
            max_workers = min(int(os.environ.get('CLEAN_WORKERS')), len(csv_files))
        
        print(f"\n📁 Processing {subdir}/source_data/ ({len(csv_files)} files) with {max_workers} workers")
        
        # Process files in parallel
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Submit all tasks
            future_to_file = {
                executor.submit(process_csv_file, csv_file, output_dir / csv_file.name): csv_file
                for csv_file in csv_files
            }
            
            # Process completed tasks with progress bar
            with tqdm(total=len(csv_files), desc=f"  Processing {subdir}") as pbar:
                for future in as_completed(future_to_file):
                    csv_file = future_to_file[future]
                    try:
                        success, message, row_count = future.result()
                        if not success or "⚠" in message:
                            print(f"  {message}")
                        pbar.update(1)
                    except Exception as e:
                        print(f"  ✗ Error processing {csv_file.name}: {e}")
                        pbar.update(1)
    
    print("\n✓ Path cleaning complete!")


if __name__ == "__main__":
    main()

