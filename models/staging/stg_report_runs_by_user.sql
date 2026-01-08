-- Staging model: Union of report runs from audit data and admin console
-- Combines COGIPF_RUNREPORT data with admin console run jobs data
-- Shows all users who ran each report and total run count per report per user
-- Cleans XML-like report names and paths to readable format using clean_cognos_path macro

CREATE OR REPLACE VIEW stg_report_runs_by_user AS
WITH audit_runs AS (
    SELECT 
        -- Clean report name using macro (extract name from XML attributes)
        clean_cognos_path_single_pass(TRIM(r.COGIPF_REPORTNAME)) AS report_name,
        -- Clean report path using macro (full cleaning with formatting)
        clean_cognos_path(TRIM(r.COGIPF_REPORTPATH)) AS report_path,
        u.COGIPF_USERNAME AS username
    FROM base.COGIPF_RUNREPORT r
    LEFT JOIN base.COGIPF_USERLOGON u 
        ON r.COGIPF_SESSIONID = u.COGIPF_SESSIONID
    WHERE r.COGIPF_REPORTNAME IS NOT NULL 
      AND r.COGIPF_REPORTNAME != ''
),
admin_console_runs AS (
    SELECT 
        TRIM(Name) AS report_name,
        TRIM(REGEXP_REPLACE(Path, ' +$', '')) AS report_path,  -- Remove trailing spaces
        TRIM("Run by") AS username
    FROM read_csv_auto('data/admin_console/run_jobs_team_content.csv', header=true)
    WHERE Path IS NOT NULL 
      AND Path != ''
      AND Name IS NOT NULL
      AND Name != ''
),
all_runs AS (
    SELECT report_name, report_path, username FROM audit_runs
    UNION ALL
    SELECT report_name, report_path, username FROM admin_console_runs
),
report_cmids AS (
    -- Look up CMIDs for reports from CMOBJECTS by matching report names
    SELECT DISTINCT
        CAST(o.CMID AS VARCHAR) AS report_cmid,
        n.NAME AS report_name
    FROM base.CMOBJECTS o
    INNER JOIN base.CMOBJNAMES_BASE n
        ON o.CMID = n.CMID
        AND n.ISDEFAULT = 1
    WHERE o.CLASSID = 10  -- CLASSID 10 = report
        AND o.DISABLED IS NULL
        AND n.NAME IS NOT NULL
        AND n.NAME != ''
),
grouped_runs AS (
    SELECT 
        report_name,
        report_path,
        string_agg(DISTINCT username, ', ' ORDER BY username) AS users,
        COUNT(DISTINCT username) AS user_count,
        COUNT(*) AS total_run_count
    FROM all_runs
    GROUP BY 
        report_name,
        report_path
)
SELECT 
    rc.report_cmid,
    gr.report_name,
    gr.report_path,
    gr.users,
    gr.user_count,
    gr.total_run_count
FROM grouped_runs gr
LEFT JOIN report_cmids rc
    ON gr.report_name = rc.report_name
ORDER BY gr.total_run_count DESC, gr.report_name;

