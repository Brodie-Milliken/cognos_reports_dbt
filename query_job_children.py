#!/usr/bin/env python3
"""Query to find all children (steps) of 'Daily Sales Scheduled Job' and format them.

Uses the clean_cognos_path macro to clean paths on-the-fly from the database.
"""
import duckdb


def get_job_children(job_path: str):
    """Get all children of a specific job.
    
    For "Daily Sales Scheduled Job", this gets all unique steps from
    all regional Daily Sales jobs that it runs.
    """
    conn = duckdb.connect('data.duckdb')
    
    # For "Daily Sales Scheduled Job", it appears to be a parent job that runs
    # all the regional Daily Sales jobs. So we need to get all unique steps
    # from all Daily Sales regional jobs (excluding the scheduled job itself).
    
    # Escape single quotes in the job path for SQL
    job_path_escaped = job_path.replace("'", "''")
    
    # Use database tables and clean paths using the clean_cognos_path macro
    if 'Daily Sales Scheduled Job' in job_path:
        query = """
            SELECT DISTINCT
                s.COGIPF_JOBSTEPPATH AS step_path,
                clean_cognos_path(s.COGIPF_JOBSTEPPATH) AS step_path_display,
                CASE 
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%report[@name=%' THEN 'Report'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%reportView[@name=%' THEN 'Report view'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%analysis[@name=%' THEN 'Analysis'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%jobDefinition[@name=%' THEN 'Job'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%agentDefinition[@name=%' THEN 'Agent'
                    ELSE 'Unknown'
                END AS step_type
            FROM base.COGIPF_RUNJOB j
            INNER JOIN base.COGIPF_RUNJOBSTEP s 
                ON j.COGIPF_SESSIONID = s.COGIPF_SESSIONID 
                AND j.COGIPF_REQUESTID = s.COGIPF_REQUESTID
            WHERE j.COGIPF_JOBPATH LIKE '%Daily Sales%'
                AND j.COGIPF_JOBPATH NOT LIKE '%Daily Sales Scheduled Job%'
                AND s.COGIPF_JOBSTEPPATH IS NOT NULL
            ORDER BY step_type, step_path_display
        """
    else:
        # For other jobs, get steps directly
        query = f"""
            SELECT DISTINCT
                s.COGIPF_JOBSTEPPATH AS step_path,
                clean_cognos_path(s.COGIPF_JOBSTEPPATH) AS step_path_display,
                CASE 
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%report[@name=%' THEN 'Report'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%reportView[@name=%' THEN 'Report view'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%analysis[@name=%' THEN 'Analysis'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%jobDefinition[@name=%' THEN 'Job'
                    WHEN s.COGIPF_JOBSTEPPATH LIKE '%agentDefinition[@name=%' THEN 'Agent'
                    ELSE 'Unknown'
                END AS step_type
            FROM base.COGIPF_RUNJOB j
            INNER JOIN base.COGIPF_RUNJOBSTEP s 
                ON j.COGIPF_SESSIONID = s.COGIPF_SESSIONID 
                AND j.COGIPF_REQUESTID = s.COGIPF_REQUESTID
            WHERE j.COGIPF_JOBPATH = '{job_path_escaped}'
                AND s.COGIPF_JOBSTEPPATH IS NOT NULL
            ORDER BY step_type, step_path_display
        """
    
    result = conn.execute(query).fetchdf()
    
    # Process results - use the cleaned display path from macro
    output = []
    for _, row in result.iterrows():
        step_type = row['step_type']
        # Use the cleaned display path from the macro
        display_path = row['step_path_display'] if 'step_path_display' in row and row['step_path_display'] else row['step_path']
        output.append((step_type, display_path))
    
    # Sort by type priority, then by path
    type_order = {'Report view': 1, 'Report': 2, 'Analysis': 3, 'Job': 4, 'Agent': 5, 'Unknown': 6}
    output.sort(key=lambda x: (type_order.get(x[0], 99), x[1]))
    
    return output


if __name__ == '__main__':
    job_path = "/content/folder[@name='Trigger Jobs']/folder[@name='Subject Area Triggers']/folder[@name='Daily Sales']/jobDefinition[@name='Daily Sales Scheduled Job']"
    
    children = get_job_children(job_path)
    
    print("Results:")
    print("=" * 80)
    for step_type, display_path in children:
        print(f"{step_type}\t\t{display_path}")

