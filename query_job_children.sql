-- Query to find all children (steps) of "Daily Sales Scheduled Job"
-- Formats output as: Type    Display Path
-- Uses clean_cognos_path macro to clean paths

WITH job_steps AS (
    SELECT DISTINCT
        s.COGIPF_JOBSTEPPATH AS step_path,
        -- Determine the type of object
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
    WHERE j.COGIPF_JOBPATH = '/content/folder[@name=''Trigger Jobs'']/folder[@name=''Subject Area Triggers'']/folder[@name=''Daily Sales'']/jobDefinition[@name=''Daily Sales Scheduled Job'']'
        AND s.COGIPF_JOBSTEPPATH IS NOT NULL
)
SELECT 
    step_type,
    clean_cognos_path(step_path) AS display_path
FROM job_steps
ORDER BY 
    CASE step_type
        WHEN 'Report view' THEN 1
        WHEN 'Report' THEN 2
        WHEN 'Analysis' THEN 3
        WHEN 'Job' THEN 4
        ELSE 5
    END,
    display_path;
