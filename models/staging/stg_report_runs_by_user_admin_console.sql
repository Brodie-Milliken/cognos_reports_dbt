-- Staging model: Report runs from admin console data
-- Shows all users who ran each report and total run count per report per user

CREATE OR REPLACE VIEW stg_report_runs_by_user_admin_console AS
WITH admin_console_runs AS (
    SELECT 
        REGEXP_REPLACE(TRIM(Path), '[ \\.]+$', '') || ' > ' || TRIM(Name) AS report_path,  -- Clean path (remove trailing spaces and periods) and add report name
        CASE 
            WHEN TRIM(Type) = 'Report view' THEN 'ReportView'
            WHEN TRIM(Type) = 'Report' THEN 'Report'
            ELSE TRIM(Type)
        END AS report_type,
        TRIM("Run by") AS username
    FROM read_csv_auto('data/admin_console/run_jobs_team_content.csv', header=true)
    WHERE Path IS NOT NULL 
      AND Path != ''
      AND Name IS NOT NULL
      AND Name != ''
),
grouped_runs AS (
    SELECT 
        report_path,
        report_type,
        string_agg(DISTINCT username, ', ' ORDER BY username) AS users,
        COUNT(*) AS total_run_count
    FROM admin_console_runs
    GROUP BY 
        report_path,
        report_type
)
SELECT 
    gr.report_path,
    gr.report_type,
    gr.users,
    gr.total_run_count
FROM grouped_runs gr
ORDER BY gr.total_run_count DESC, gr.report_path;

