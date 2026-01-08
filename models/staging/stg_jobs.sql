-- Staging model: Extract job definitions from execution data and metadata
-- Starts with jobs from CMOBJECTS to ensure proper CMID matching
-- Enriches with trigger/scheduling info from CMOBJPROPS11 and schedule frequency from CMOBJPROPS2
-- Combines with admin console scheduled jobs data where available

CREATE OR REPLACE VIEW stg_jobs AS
WITH job_cmids AS (
    -- Start with all jobs from CMOBJECTS to ensure we have proper CMIDs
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
schedule_info AS (
    -- Get schedule frequency from CMOBJPROPS2
    -- Format as "Every N day(s)", "Every N week(s)", etc.
    -- Check both active and inactive schedules (some may be inactive but still show the schedule pattern)
    SELECT DISTINCT
        CAST(p2.CMID AS VARCHAR) AS job_cmid,
        CASE 
            WHEN p2.TYPE = 0 THEN 
                CASE 
                    WHEN p2.EVERYNPERIODS = 1 THEN 'Every 1 day(s)'
                    WHEN p2.EVERYNPERIODS > 1 THEN 'Every ' || CAST(p2.EVERYNPERIODS AS VARCHAR) || ' day(s)'
                    ELSE 'Daily'
                END
            WHEN p2.TYPE = 1 THEN 
                CASE 
                    WHEN p2.EVERYNPERIODS = 1 THEN 'Every 1 week(s)'
                    WHEN p2.EVERYNPERIODS > 1 THEN 'Every ' || CAST(p2.EVERYNPERIODS AS VARCHAR) || ' week(s)'
                    ELSE 'Weekly'
                END
            WHEN p2.TYPE = 2 THEN 
                CASE 
                    WHEN p2.EVERYNPERIODS = 1 THEN 'Every 1 month(s)'
                    WHEN p2.EVERYNPERIODS > 1 THEN 'Every ' || CAST(p2.EVERYNPERIODS AS VARCHAR) || ' month(s)'
                    ELSE 'Monthly'
                END
            WHEN p2.TYPE = 4 THEN 
                CASE 
                    WHEN p2.EVERYNPERIODS = 1 THEN 'Every 1 hour(s)'
                    WHEN p2.EVERYNPERIODS > 1 THEN 'Every ' || CAST(p2.EVERYNPERIODS AS VARCHAR) || ' hour(s)'
                    ELSE 'Hourly'
                END
            WHEN p2.TYPE = 7 THEN 'Event-based or trigger-based'
            ELSE 'Other schedule'
        END AS schedule_frequency
    FROM base.CMOBJPROPS2 p2
    WHERE p2.ACTIVE = 1
    -- Also try to get schedule from trigger objects if they exist
    UNION
    SELECT DISTINCT
        CAST(p11.CMID AS VARCHAR) AS job_cmid,
        CASE 
            WHEN p2_trigger.TYPE = 0 THEN 
                CASE 
                    WHEN p2_trigger.EVERYNPERIODS = 1 THEN 'Every 1 day(s)'
                    WHEN p2_trigger.EVERYNPERIODS > 1 THEN 'Every ' || CAST(p2_trigger.EVERYNPERIODS AS VARCHAR) || ' day(s)'
                    ELSE 'Daily'
                END
            WHEN p2_trigger.TYPE = 1 THEN 
                CASE 
                    WHEN p2_trigger.EVERYNPERIODS = 1 THEN 'Every 1 week(s)'
                    WHEN p2_trigger.EVERYNPERIODS > 1 THEN 'Every ' || CAST(p2_trigger.EVERYNPERIODS AS VARCHAR) || ' week(s)'
                    ELSE 'Weekly'
                END
            WHEN p2_trigger.TYPE = 4 THEN 
                CASE 
                    WHEN p2_trigger.EVERYNPERIODS = 1 THEN 'Every 1 hour(s)'
                    WHEN p2_trigger.EVERYNPERIODS > 1 THEN 'Every ' || CAST(p2_trigger.EVERYNPERIODS AS VARCHAR) || ' hour(s)'
                    ELSE 'Hourly'
                END
            ELSE 'Trigger-based schedule'
        END AS schedule_frequency
    FROM base.CMOBJPROPS11 p11
    INNER JOIN base.CMOBJNAMES_BASE trigger_n ON trigger_n.NAME = p11.SCHEDTRIGNAME AND trigger_n.ISDEFAULT = 1
    INNER JOIN base.CMOBJECTS trigger_o ON trigger_n.CMID = trigger_o.CMID
    LEFT JOIN base.CMOBJPROPS2 p2_trigger ON trigger_o.CMID = p2_trigger.CMID AND p2_trigger.ACTIVE = 1
    WHERE p11.SCHEDTRIGNAME IS NOT NULL
    AND p2_trigger.CMID IS NOT NULL
)
SELECT 
    jc.job_name,
    jc.job_cmid,
    ti.trigger_name,
    si.schedule_frequency
FROM job_cmids jc
LEFT JOIN trigger_info ti
    ON jc.job_cmid = ti.job_cmid
LEFT JOIN schedule_info si
    ON jc.job_cmid = si.job_cmid
ORDER BY jc.job_name;

