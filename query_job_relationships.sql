-- Query to show how jobs relate to the things they run
-- 
-- This query joins COGIPF_RUNJOB (jobs) to COGIPF_RUNJOBSTEP (job steps)
-- to show what each job step executes (reports, reportViews, other jobs, agents, etc.)
--
-- Join keys:
--   - COGIPF_SESSIONID: Session identifier
--   - COGIPF_REQUESTID: Request identifier

SELECT 
    j.COGIPF_JOBPATH AS job_path,
    clean_cognos_path(j.COGIPF_JOBPATH) AS job_path_display,
    j.COGIPF_STATUS AS job_status,
    j.COGIPF_RUNTIME AS job_runtime_ms,
    s.COGIPF_JOBSTEPPATH AS step_path,
    clean_cognos_path(s.COGIPF_JOBSTEPPATH) AS step_path_display,
    s.COGIPF_TARGET_TYPE AS step_type,
    s.COGIPF_STATUS AS step_status,
    s.COGIPF_RUNTIME AS step_runtime_ms,
    -- Extract what type of object the step runs based on the path
    CASE 
        WHEN s.COGIPF_JOBSTEPPATH LIKE '%report[@name=%' THEN 'Report'
        WHEN s.COGIPF_JOBSTEPPATH LIKE '%reportView[@name=%' THEN 'ReportView'
        WHEN s.COGIPF_JOBSTEPPATH LIKE '%analysis[@name=%' THEN 'Analysis'
        WHEN s.COGIPF_JOBSTEPPATH LIKE '%jobDefinition[@name=%' THEN 'Job'
        ELSE 'Unknown'
    END AS step_object_type
FROM COGIPF_RUNJOB j
INNER JOIN COGIPF_RUNJOBSTEP s 
    ON j.COGIPF_SESSIONID = s.COGIPF_SESSIONID 
    AND j.COGIPF_REQUESTID = s.COGIPF_REQUESTID
WHERE j.COGIPF_JOBPATH IS NOT NULL
    AND s.COGIPF_JOBSTEPPATH IS NOT NULL
ORDER BY j.COGIPF_LOCALTIMESTAMP DESC, j.COGIPF_JOBPATH, s.COGIPF_JOBSTEPPATH
LIMIT 100;

-- Summary query: Count what types of objects jobs run
SELECT 
    CASE 
        WHEN COGIPF_JOBSTEPPATH LIKE '%report[@name=%' THEN 'Report'
        WHEN COGIPF_JOBSTEPPATH LIKE '%reportView[@name=%' THEN 'ReportView'
        WHEN COGIPF_JOBSTEPPATH LIKE '%analysis[@name=%' THEN 'Analysis'
        WHEN COGIPF_JOBSTEPPATH LIKE '%jobDefinition[@name=%' THEN 'Job'
        WHEN COGIPF_JOBSTEPPATH LIKE '%agentDefinition[@name=%' THEN 'Agent'
        ELSE 'Unknown'
    END AS object_type,
    COUNT(*) AS count,
    COUNT(DISTINCT COGIPF_JOBSTEPPATH) AS distinct_objects
FROM COGIPF_RUNJOBSTEP
WHERE COGIPF_JOBSTEPPATH IS NOT NULL
GROUP BY object_type
ORDER BY count DESC;

-- Query: Jobs and their step counts
SELECT 
    j.COGIPF_JOBPATH AS job_path,
    COUNT(DISTINCT s.COGIPF_STEPID) AS num_steps,
    COUNT(DISTINCT s.COGIPF_JOBSTEPPATH) AS num_unique_objects_run,
    SUM(s.COGIPF_RUNTIME) AS total_step_runtime_ms,
    j.COGIPF_RUNTIME AS job_runtime_ms
FROM COGIPF_RUNJOB j
LEFT JOIN COGIPF_RUNJOBSTEP s 
    ON j.COGIPF_SESSIONID = s.COGIPF_SESSIONID 
    AND j.COGIPF_REQUESTID = s.COGIPF_REQUESTID
WHERE j.COGIPF_JOBPATH IS NOT NULL
GROUP BY j.COGIPF_JOBPATH, j.COGIPF_RUNTIME
ORDER BY num_steps DESC, job_path
LIMIT 50;

