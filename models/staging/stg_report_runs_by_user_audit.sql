-- Staging model: Report runs from audit data (COGIPF_RUNREPORT)
-- Shows all users who ran each report and total run count per report per user

CREATE OR REPLACE VIEW stg_report_runs_by_user_audit AS
WITH audit_runs AS (
    SELECT 
        TRIM(r.COGIPF_REPORTPATH) AS report_path,
        -- Determine report type from path structure
        CASE 
            WHEN r.COGIPF_REPORTPATH LIKE '%reportView[@name=%' OR r.COGIPF_REPORTPATH LIKE '%reportview[@name=%' THEN 'ReportView'
            WHEN r.COGIPF_REPORTPATH LIKE '%report[@name=%' THEN 'Report'
            WHEN r.COGIPF_REPORTPATH LIKE '%analysis[@name=%' THEN 'Analysis'
            ELSE 'Unknown'
        END AS report_type,
        u.COGIPF_USERNAME AS username
    FROM base.COGIPF_RUNREPORT r
    LEFT JOIN base.COGIPF_USERLOGON u 
        ON r.COGIPF_SESSIONID = u.COGIPF_SESSIONID
    WHERE r.COGIPF_REPORTNAME IS NOT NULL 
      AND r.COGIPF_REPORTNAME != ''
),
grouped_runs AS (
    SELECT 
        report_path,
        report_type,
        string_agg(DISTINCT username, ', ' ORDER BY username) AS users,
        COUNT(DISTINCT username) AS user_count,
        COUNT(*) AS total_run_count
    FROM audit_runs
    GROUP BY 
        report_path,
        report_type
)
SELECT 
    gr.report_path,
    gr.report_type,
    gr.users,
    gr.user_count,
    gr.total_run_count
FROM grouped_runs gr
ORDER BY gr.total_run_count DESC, gr.report_path;

