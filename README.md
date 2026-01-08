# Oracle SQL Query Tool

A CLI tool for executing SQL queries against Oracle databases to analyze report lineage and relationships in Cognos metadata.

## Prerequisites

- Python 3.7+
- Oracle database access credentials
- `.env` file with database connection details

## Installation

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Create a `.env` file in the project root with the following variables:
```
ORACLE_USERNAME=your_username
ORACLE_PASSWORD=your_password
ORACLE_HOST=your_host
ORACLE_PORT=1521
ORACLE_SERVICE_NAME=your_service_name
```

## Usage

### Run a SQL File

Execute a SQL file against the database:

```bash
python query_tool.py run-file sql/cmrefnoord2.sql
```

### Run a Direct Query

Execute a SQL query directly from the command line:

```bash
python query_tool.py run-query "SELECT * FROM CMREFNOORD2 WHERE CMID = 241427"
```

### Output Formats

By default, results are output in CSV format. You can specify JSON format:

```bash
python query_tool.py run-file sql/cmrefnoord2.sql --format json
python query_tool.py run-query "SELECT * FROM CMREFNOORD2" --format json
```

### Pipe Output to Files

Since CSV output goes to stdout, you can pipe it to files:

```bash
python query_tool.py run-file sql/test_reference_tables.sql > results.csv
```

## SQL Query Files

The `sql/` directory contains pre-built queries for testing reference tables:

- **`cmrefnoord2.sql`**: Tests CMREFNOORD2 table (simple unordered references)
- **`cmreford2.sql`**: Tests CMREFORD2 table (ordered references)
- **`cmrefnoord1.sql`**: Tests CMREFNOORD1 table (property-based unordered references)
- **`cmreford1.sql`**: Tests CMREFORD1 table (property-based ordered references)
- **`test_reference_tables.sql`**: Combined test query for all reference tables
- **`find_reports_by_name.sql`**: Find reports by name pattern matching
- **`find_relationship_by_name.sql`**: Find relationships between reports by name
- **`find_all_reportviews_for_source.sql`**: Find all reportViews that reference a specific source report (by CMID)
- **`find_all_reportviews_for_source_by_name.sql`**: Find all reportViews that reference a specific source report (by name)
- **`find_recently_run_reports.sql`**: Find reports modified in the last 30 days (proxy for recent execution)
- **`find_recently_run_reports_detailed.sql`**: Comprehensive query combining modification dates and view counts
- **`find_recently_run_reports_by_name.sql`**: Find specific reports by name that were recently modified

## Testing Report Relationships

To find the relationship between two reports (e.g., CMID 241427 and 348577), run:

```bash
python query_tool.py run-file sql/test_reference_tables.sql
```

This will show which reference tables contain the relationship and what type of relationship exists.

### Individual Table Tests

You can also test each table individually:

```bash
# Test simple unordered references
python query_tool.py run-file sql/cmrefnoord2.sql

# Test ordered references
python query_tool.py run-file sql/cmreford2.sql

# Test property-based unordered references
python query_tool.py run-file sql/cmrefnoord1.sql

# Test property-based ordered references
python query_tool.py run-file sql/cmreford1.sql

# Find all reportViews that reference "Daily-Weekly Sales by Region"
python query_tool.py run-file sql/find_all_reportviews_for_source_by_name.sql
```

## Output

The tool outputs:
- Query results in CSV or JSON format (to stdout)
- Execution summary (to stderr):
  - Query execution time
  - Number of rows returned

Example output:
```
relationship_type,CMID,REFCMID
Direct: 241427 -> 348577,241427,348577

-- Query executed in 0.123 seconds
-- Rows returned: 1
```

## Error Handling

The tool provides clear error messages for:
- Missing environment variables
- Database connection failures
- SQL execution errors
- Missing SQL files

## Project Structure

```
all_reports/
├── .env                          # Database credentials (not in git)
├── requirements.txt              # Python dependencies
├── query_tool.py                 # Main CLI tool
├── db/
│   └── connection.py            # Database connection handler
├── sql/
│   ├── test_reference_tables.sql # Combined test queries
│   ├── cmrefnoord2.sql           # Query CMREFNOORD2 table
│   ├── cmreford2.sql             # Query CMREFORD2 table
│   ├── cmrefnoord1.sql           # Query CMREFNOORD1 table
│   └── cmreford1.sql             # Query CMREFORD1 table
└── README.md                     # This file
```

## Reference Tables Explained

The Cognos metadata contains several reference tables that link objects. All tables are in the `CSTORE_C11_PROD` schema:

- **CMREFNOORD2**: Simple unordered references (CMID → REFCMID)
- **CMREFORD2**: Ordered references (CMID, ORD → REFCMID)
- **CMREFNOORD1**: Property-based unordered references (PROPID, CMID → REFCMID)
- **CMREFORD1**: Property-based ordered references (PROPID, CMID, ORD → REFCMID)

For reportViews, these tables typically contain the relationship between the reportView (CMID) and the source report it references (REFCMID).

**Note:** All SQL files use the correct schema prefix (`CSTORE_C11_PROD`) and table names (`CMOBJNAMES_BASE` for object names).

