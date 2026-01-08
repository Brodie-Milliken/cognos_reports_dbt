-- Staging model: Bridge table linking jobs to what they run
-- Each row represents a unique job step (job → what it runs)
-- Extracted from COGIPF_RUNJOBSTEP execution data
-- Uses DISTINCT to get unique step definitions per job
-- Looks up CMIDs for both jobs and steps from CMOBJECTS

CREATE OR REPLACE VIEW stg_job_steps AS
WITH job_steps AS (
    SELECT DISTINCT
        j.COGIPF_JOBPATH_ITEM_NAME AS job_name,
        s.COGIPF_JOBSTEPPATH_ITEM_NAME AS step_name,
        -- Determine what type of object the step runs based on the path
        CASE 
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%report[@name=%' THEN 'Report'
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%reportView[@name=%' THEN 'ReportView'
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%analysis[@name=%' THEN 'Analysis'
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%jobDefinition[@name=%' THEN 'Job'
            WHEN s.COGIPF_JOBSTEPPATH LIKE '%agentDefinition[@name=%' THEN 'Agent'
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
job_cmids AS (
    -- Look up CMIDs for jobs from CMOBJECTS
    SELECT DISTINCT
        CAST(o.CMID AS VARCHAR) AS job_cmid,
        n.NAME AS job_name
    FROM base.CMOBJECTS o
    INNER JOIN base.CMOBJNAMES_BASE n
        ON o.CMID = n.CMID
        AND n.ISDEFAULT = 1
    WHERE o.CLASSID != 10  -- Exclude reports
        AND o.DISABLED IS NULL
        AND n.NAME IS NOT NULL
        AND n.NAME != ''
),
step_cmids AS (
    -- Look up CMIDs for steps from CMOBJECTS
    -- Steps can be reports (CLASSID 10), reportViews, jobs, etc.
    SELECT DISTINCT
        CAST(o.CMID AS VARCHAR) AS step_cmid,
        n.NAME AS step_name
    FROM base.CMOBJECTS o
    INNER JOIN base.CMOBJNAMES_BASE n
        ON o.CMID = n.CMID
        AND n.ISDEFAULT = 1
    WHERE o.DISABLED IS NULL
        AND n.NAME IS NOT NULL
        AND n.NAME != ''
)
SELECT 
    jc.job_cmid,
    js.step_name,
    sc.step_cmid,
    js.step_object_type,
    js.target_type
FROM job_steps js
LEFT JOIN job_cmids jc
    ON js.job_name = jc.job_name
LEFT JOIN step_cmids sc
    ON js.step_name = sc.step_name
ORDER BY 
    jc.job_cmid,
    CASE js.step_object_type
        WHEN 'ReportView' THEN 1
        WHEN 'Report' THEN 2
        WHEN 'Analysis' THEN 3
        WHEN 'Job' THEN 4
        WHEN 'Agent' THEN 5
        ELSE 6
    END,
    js.step_name;

