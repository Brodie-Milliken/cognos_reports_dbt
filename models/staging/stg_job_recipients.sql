-- Staging model: Bridge table for job and step recipients
-- Extracts email addresses from CMOBJPROPS26 (metadata, XML format) and COGIPF_PARAMETER (execution-time, comma-separated)
-- Handles both job-level and step-level recipients

CREATE OR REPLACE VIEW stg_job_recipients AS
WITH recipients_from_metadata AS (
    -- Extract recipients from CMOBJPROPS26 (job definition metadata)
    -- Format: <item xsi:type="bus:addressSMTP">email@domain.com</item>
    SELECT DISTINCT
        NULL AS job_path,  -- Will need to join to get path
        NULL AS step_path,
        REGEXP_EXTRACT(
            p26.DELIVOPTIONS,
            '<item[^>]*xsi:type="bus:addressSMTP"[^>]*>([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})</item>',
            1
        ) AS email_address,
        CASE 
            WHEN p26.DELIVOPTIONS LIKE '%toAddress%' THEN 'toAddress'
            WHEN p26.DELIVOPTIONS LIKE '%ccAddress%' THEN 'ccAddress'
            ELSE 'unknown'
        END AS recipient_type,
        'metadata' AS source
    FROM base.CMOBJPROPS26 p26
    WHERE p26.DELIVOPTIONS LIKE '%addressSMTP%'
        AND REGEXP_EXTRACT(
            p26.DELIVOPTIONS,
            '<item[^>]*xsi:type="bus:addressSMTP"[^>]*>([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})</item>',
            1
        ) IS NOT NULL
),
recipients_from_execution_job AS (
    -- Get recipients from execution parameters at job level
    SELECT DISTINCT
        j.COGIPF_JOBPATH AS job_path,
        NULL AS step_path,
        TRIM(t.email) AS email_address,
        p.COGIPF_PARAMETER_NAME AS recipient_type,
        'execution' AS source
    FROM base.COGIPF_PARAMETER p
    INNER JOIN base.COGIPF_RUNJOB j
        ON p.COGIPF_SESSIONID = j.COGIPF_SESSIONID
        AND p.COGIPF_REQUESTID = j.COGIPF_REQUESTID
    CROSS JOIN unnest(string_split(p.COGIPF_PARAMETER_VALUE, ',')) AS t(email)
    WHERE j.COGIPF_JOBPATH IS NOT NULL
        AND p.COGIPF_PARAMETER_NAME IN ('toAddress', 'ccAddress')
        AND p.COGIPF_TARGET_TYPE = 'JobDefinition'
        AND TRIM(t.email) LIKE '%@%'
        AND TRIM(t.email) != ''
),
recipients_from_execution_step AS (
    -- Get recipients from execution parameters at step level
    SELECT DISTINCT
        j.COGIPF_JOBPATH AS job_path,
        s.COGIPF_JOBSTEPPATH AS step_path,
        s.COGIPF_JOBSTEPPATH_ITEM_NAME AS step_name,
        TRIM(t.email) AS email_address,
        p.COGIPF_PARAMETER_NAME AS recipient_type,
        'execution' AS source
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
),
metadata_with_paths AS (
    -- Metadata recipients (no path information available yet)
    SELECT DISTINCT
        NULL AS job_path,
        NULL AS step_path,
        NULL AS step_name,
        rm.email_address,
        rm.recipient_type,
        rm.source
    FROM recipients_from_metadata rm
    WHERE rm.email_address IS NOT NULL
),
all_recipients AS (
    SELECT 
        job_path,
        step_path,
        step_name,
        email_address,
        recipient_type,
        source
    FROM metadata_with_paths
    
    UNION ALL
    
    SELECT 
        job_path,
        step_path,
        NULL AS step_name,
        email_address,
        recipient_type,
        source
    FROM recipients_from_execution_job
    WHERE email_address IS NOT NULL
    
    UNION ALL
    
    SELECT 
        job_path,
        step_path,
        step_name,
        email_address,
        recipient_type,
        source
    FROM recipients_from_execution_step
    WHERE email_address IS NOT NULL
)
SELECT DISTINCT
    ar.email_address,
    ar.recipient_type,
    ar.source
FROM all_recipients ar
WHERE ar.email_address IS NOT NULL
    AND ar.email_address != ''
ORDER BY 
    ar.recipient_type,
    ar.email_address;

