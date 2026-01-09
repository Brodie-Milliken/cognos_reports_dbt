-- Staging model: Daily Sales Scheduled Job CMIDs
-- Identifies all CMIDs for the "Daily Sales Scheduled Job" 
-- Note: There are TWO jobs with this name in the system

CREATE OR REPLACE VIEW stg_daily_sales_job_cmid AS
SELECT 
    CAST(o.CMID AS VARCHAR) AS job_cmid,
    n.NAME AS job_name,
    o.CLASSID,
    CASE 
        WHEN o.DISABLED IS NULL THEN 'Enabled'
        ELSE 'Disabled'
    END AS status,
    CASE 
        WHEN EXISTS (
            SELECT 1 FROM stg.stg_jobs sj 
            WHERE sj.job_cmid = CAST(o.CMID AS VARCHAR)
        ) THEN 'Yes'
        ELSE 'No'
    END AS in_stg_jobs
FROM base.CMOBJECTS o
INNER JOIN base.CMOBJNAMES_BASE n
    ON o.CMID = n.CMID
    AND n.ISDEFAULT = 1
WHERE n.NAME = 'Daily Sales Scheduled Job'
    AND o.CLASSID != 10  -- Exclude reports (CLASSID 10);

