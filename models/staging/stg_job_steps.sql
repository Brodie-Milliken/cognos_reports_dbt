-- Staging model: Bridge table linking jobs to what they run
-- Each row represents a unique job step (job → what it runs) with recipient information
-- Extracted from COGIPF_RUNJOBSTEP execution data
-- Uses DISTINCT to get unique step definitions per job
-- Includes step-level recipients from COGIPF_PARAMETER

CREATE OR REPLACE VIEW stg_job_steps AS
WITH job_steps AS (
    SELECT DISTINCT
        j.COGIPF_JOBPATH AS job_path,
        s.COGIPF_JOBSTEPPATH AS step_path,
        -- Determine what type of object the step runs based on the path
        CASE 
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%report[@name=%' THEN 'Report'
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%reportView[@name=%' THEN 'ReportView'
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%analysis[@name=%' THEN 'Analysis'
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%jobDefinition[@name=%' THEN 'Job'
            ELSE 'Unknown'
        END AS step_object_type,
        s.COGIPF_TARGET_TYPE AS target_type
    FROM base.COGIPF_RUNJOB j
    INNER JOIN base.COGIPF_RUNJOBSTEP s 
        ON j.COGIPF_SESSIONID = s.COGIPF_SESSIONID 
        AND j.COGIPF_REQUESTID = s.COGIPF_REQUESTID
    WHERE j.COGIPF_JOBPATH IS NOT NULL
        AND s.COGIPF_JOBSTEPPATH IS NOT NULL
),
step_recipients AS (
    -- Get recipients from execution parameters at step level, aggregated by job and step path
    SELECT DISTINCT
        j.COGIPF_JOBPATH AS job_path,
        s.COGIPF_JOBSTEPPATH AS step_path,
        TRIM(t.email) AS email_address,
        p.COGIPF_PARAMETER_NAME AS recipient_type
    FROM base.COGIPF_PARAMETER p
    INNER JOIN base.COGIPF_RUNJOBSTEP s
        ON p.COGIPF_SESSIONID = s.COGIPF_SESSIONID
        AND p.COGIPF_REQUESTID = s.COGIPF_REQUESTID
        AND p.COGIPF_STEPID = s.COGIPF_STEPID
    INNER JOIN base.COGIPF_RUNJOB j
        ON s.COGIPF_SESSIONID = j.COGIPF_SESSIONID
        AND s.COGIPF_REQUESTID = j.COGIPF_REQUESTID
    CROSS JOIN unnest(string_split(p.COGIPF_PARAMETER_VALUE, ',')) AS t(email)
    WHERE j.COGIPF_JOBPATH IS NOT NULL
        AND s.COGIPF_JOBSTEPPATH IS NOT NULL
        AND p.COGIPF_PARAMETER_NAME IN ('toAddress', 'ccAddress')
        AND p.COGIPF_TARGET_TYPE = 'JobStepDefinition'
        AND TRIM(t.email) LIKE '%@%'
        AND TRIM(t.email) != ''
)
SELECT DISTINCT
    js.job_path,
    js.step_path,
    js.step_object_type,
    js.target_type,
    sr.email_address,
    sr.recipient_type
FROM job_steps js
LEFT JOIN step_recipients sr
    ON js.job_path = sr.job_path
    AND js.step_path = sr.step_path
ORDER BY 
    js.job_path,
    CASE js.step_object_type
        WHEN 'ReportView' THEN 1
        WHEN 'Report' THEN 2
        WHEN 'Analysis' THEN 3
        WHEN 'Job' THEN 4
        WHEN 'Agent' THEN 5
        ELSE 6
    END,
    js.step_path,
    sr.recipient_type,
    sr.email_address;

