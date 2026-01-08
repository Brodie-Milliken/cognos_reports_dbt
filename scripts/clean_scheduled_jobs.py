"""Clean scheduled_jobs.txt file and convert to CSV format.

This script parses the multi-line scheduled_jobs.txt file, cleans the "Scheduled by" field
by removing parentheses and all content within them, strips "Path: " prefix from Path field,
removes the Status and Priority columns, and splits output into two CSV files based on
whether the Path starts with "My Folders" or "Team Content".
"""
import csv
from pathlib import Path


def clean_scheduled_by_field(scheduled_by_text: str) -> str:
    """Strip parentheses and all content within them from Scheduled by field.
    
    Args:
        scheduled_by_text: The original Scheduled by field text
        
    Returns:
        Cleaned name without parentheses content
    """
    # Extract text before the first opening parenthesis
    if '(' in scheduled_by_text:
        return scheduled_by_text.split('(')[0].strip()
    return scheduled_by_text.strip()


def clean_path_field(path_text: str) -> str:
    """Strip "Path: " prefix from Path field.
    
    Args:
        path_text: The original Path field text
        
    Returns:
        Path without "Path: " prefix
    """
    if path_text.startswith("Path: "):
        return path_text[6:].strip()  # Remove "Path: " (6 characters)
    return path_text.strip()


def parse_scheduled_jobs_file(input_path: Path) -> list[dict]:
    """Parse the multi-line scheduled_jobs.txt file into records.
    
    Args:
        input_path: Path to the input txt file
        
    Returns:
        List of dictionaries, each representing a record
    """
    records = []
    
    with open(input_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    # Skip header lines (1-12) and start parsing from line 13 (index 12)
    # Pattern: Type, blank, Name, blank, Modified, blank, Scheduled by, blank, 
    #          Status, blank, Priority, blank, blank, blank, Path, blank
    # Each record spans 16 lines
    i = 12  # Start after headers/metadata
    
    while i < len(lines):
        # Check if we have a complete record (7 fields + blank lines = 16 lines)
        if i + 15 < len(lines):
            record_type = lines[i].strip()
            name = lines[i + 2].strip()
            modified = lines[i + 4].strip()
            scheduled_by = lines[i + 6].strip()
            # Skip status at i + 8
            # Skip priority at i + 10
            path = lines[i + 14].strip()
            
            # Only process if we have valid data (non-empty type)
            if record_type:
                records.append({
                    'Type': record_type,
                    'Name': name,
                    'Modified': modified,
                    'Scheduled by': clean_scheduled_by_field(scheduled_by),
                    'Path': clean_path_field(path)
                })
            
            # Move to next record (skip 16 lines: 7 fields + 9 blank lines)
            i += 16
        else:
            break
    
    return records


def split_records_by_path(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split records into two groups based on Path field.
    
    Args:
        records: List of record dictionaries
        
    Returns:
        Tuple of (my_folders_records, team_content_records)
    """
    my_folders_records = []
    team_content_records = []
    
    for record in records:
        path = record.get('Path', '').strip()  # Ensure no leading/trailing whitespace
        if path.startswith('My Folders'):
            my_folders_records.append(record)
        elif path.startswith('Team Content'):
            team_content_records.append(record)
        else:
            # Handle edge cases - default to Team Content if path doesn't match either
            # (or could be logged/warned)
            team_content_records.append(record)
    
    return my_folders_records, team_content_records


def write_csv(records: list[dict], output_path: Path):
    """Write records to CSV file.
    
    Args:
        records: List of record dictionaries
        output_path: Path to output CSV file
    """
    if not records:
        print(f"No records to write to {output_path}")
        return
    
    fieldnames = ['Type', 'Name', 'Modified', 'Scheduled by', 'Path']
    
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)
    
    print(f"✓ Wrote {len(records)} records to {output_path}")


def main():
    """Main function to clean scheduled_jobs.txt and create split CSV files."""
    # Set up paths
    script_dir = Path(__file__).parent
    project_root = script_dir.parent
    input_path = project_root / "data" / "admin_console" / "source_data" / "scheduled_jobs.txt"
    my_folders_output = project_root / "data" / "admin_console" / "scheduled_jobs_my_folders.csv"
    team_content_output = project_root / "data" / "admin_console" / "scheduled_jobs_team_content.csv"
    
    # Parse and clean the file
    print(f"Reading from {input_path}")
    records = parse_scheduled_jobs_file(input_path)
    print(f"Parsed {len(records)} total records")
    
    # Split records by path
    my_folders_records, team_content_records = split_records_by_path(records)
    print(f"Split into {len(my_folders_records)} 'My Folders' records and {len(team_content_records)} 'Team Content' records")
    
    # Write to CSV files
    print(f"\nWriting to {my_folders_output}")
    write_csv(my_folders_records, my_folders_output)
    
    print(f"\nWriting to {team_content_output}")
    write_csv(team_content_records, team_content_output)


if __name__ == "__main__":
    main()

