-- Staging model: Extract job definitions from execution data and metadata
-- Uses COGIPF_RUNJOB to identify unique jobs, then looks up CMIDs from CMOBJECTS
-- Enriches with trigger/scheduling info from CMOBJPROPS11
-- Combines with admin console scheduled jobs data where available

CREATE OR REPLACE VIEW stg_jobs AS
WITH execution_jobs AS (
    SELECT DISTINCT
        j.COGIPF_JOBPATH_ITEM_NAME AS job_name,
        COUNT(*) AS execution_count,
        MIN(j.COGIPF_LOCALTIMESTAMP) AS first_execution,
        MAX(j.COGIPF_LOCALTIMESTAMP) AS last_execution,
        AVG(j.COGIPF_RUNTIME) AS avg_runtime_ms,
        COUNT(CASE WHEN j.COGIPF_STATUS = 'Success' THEN 1 END) AS success_count,
        COUNT(CASE WHEN j.COGIPF_STATUS = 'Failure' THEN 1 END) AS failure_count
    FROM base.COGIPF_RUNJOB j
    WHERE j.COGIPF_JOBPATH IS NOT NULL
        AND j.COGIPF_JOBPATH != ''
    GROUP BY 
        j.COGIPF_JOBPATH_ITEM_NAME
),
job_cmids AS (
    -- Look up CMIDs from CMOBJECTS by matching job names
    -- Try to match jobs (CLASSID unknown, so we'll match by name and exclude reports)
    SELECT DISTINCT
        CAST(o.CMID AS VARCHAR) AS job_cmid,
        n.NAME AS job_name
    FROM base.CMOBJECTS o
    INNER JOIN base.CMOBJNAMES_BASE n
        ON o.CMID = n.CMID
        AND n.ISDEFAULT = 1
    WHERE o.CLASSID != 10  -- Exclude reports (CLASSID 10)
        AND o.DISABLED IS NULL
        AND n.NAME IS NOT NULL
        AND n.NAME != ''
),
trigger_info AS (
    -- Get trigger names from CMOBJPROPS11
    SELECT DISTINCT
        CAST(p11.CMID AS VARCHAR) AS job_cmid,
        p11.SCHEDTRIGNAME AS trigger_name
    FROM base.CMOBJPROPS11 p11
    WHERE p11.SCHEDTRIGNAME IS NOT NULL
        AND p11.SCHEDTRIGNAME != ''
),
admin_console_jobs AS (
    -- Get scheduled jobs from admin console
    SELECT DISTINCT
        TRIM(Name) AS job_name,
        TRIM("Scheduled by") AS scheduled_by,
        strptime("Modified", '%B %d, %Y %I:%M:%S %p') AS last_modified
    FROM read_csv_auto('data/admin_console/scheduled_jobs_team_content.csv', header=true)
    WHERE Type = 'Job'
      AND Name IS NOT NULL
      AND Name != ''
)
SELECT 
    ej.job_name,
    jc.job_cmid,
    ti.trigger_name,
    ej.execution_count,
    ej.first_execution,
    ej.last_execution,
    ej.avg_runtime_ms,
    ej.success_count,
    ej.failure_count,
    acj.scheduled_by,
    acj.last_modified
FROM execution_jobs ej
LEFT JOIN job_cmids jc
    ON ej.job_name = jc.job_name
LEFT JOIN trigger_info ti
    ON jc.job_cmid = ti.job_cmid
LEFT JOIN admin_console_jobs acj
    ON ej.job_name = acj.job_name
ORDER BY ej.execution_count DESC, ej.job_name;

