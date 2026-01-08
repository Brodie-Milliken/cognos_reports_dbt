-- Intermediate model: Reports, Report Views, and Analysis scheduled by jobs
-- Handles up to 2 layers of indirection (Job → Job → Report/ReportView/Analysis)
-- Aggregates all recipients from all job steps in the chain to the final object
-- Each final object "owns" all recipients from the job steps above it

CREATE OR REPLACE VIEW stg_report_runs_by_job AS
WITH direct_scheduled AS (
    -- Layer 1: Job → Report/ReportView/Analysis (direct relationships)
    SELECT 
        job_path AS parent_job_path,
        CAST(NULL AS VARCHAR) AS intermediate_job_path,
        step_path AS final_object_path,
        step_object_type AS final_object_type,
        email_address,
        recipient_type
    FROM stg_job_steps
    WHERE step_object_type IN ('Report', 'ReportView', 'Analysis')
),
indirect_relationships AS (
    -- Layer 2: All Job → Job → Report/ReportView/Analysis relationships
    SELECT DISTINCT
        parent.job_path AS parent_job_path,
        parent.step_path AS intermediate_job_path,
        child.step_path AS final_object_path,
        child.step_object_type AS final_object_type
    FROM stg_job_steps parent
    INNER JOIN stg_job_steps child
        ON parent.step_path = child.job_path
        AND parent.step_object_type = 'Job'
    WHERE child.step_object_type IN ('Report', 'ReportView', 'Analysis')
),
indirect_parent_recipients AS (
    -- Recipients from parent job step in indirect relationships
    SELECT 
        ir.parent_job_path,
        ir.intermediate_job_path,
        ir.final_object_path,
        ir.final_object_type,
        parent.email_address,
        parent.recipient_type
    FROM indirect_relationships ir
    INNER JOIN stg_job_steps parent
        ON ir.parent_job_path = parent.job_path
        AND ir.intermediate_job_path = parent.step_path
    WHERE parent.email_address IS NOT NULL
),
indirect_child_recipients AS (
    -- Recipients from child job step in indirect relationships
    SELECT 
        ir.parent_job_path,
        ir.intermediate_job_path,
        ir.final_object_path,
        ir.final_object_type,
        child.email_address,
        child.recipient_type
    FROM indirect_relationships ir
    INNER JOIN stg_job_steps child
        ON ir.intermediate_job_path = child.job_path
        AND ir.final_object_path = child.step_path
    WHERE child.email_address IS NOT NULL
),
all_recipients AS (
    -- Combine all recipients from direct and indirect relationships
    SELECT 
        parent_job_path,
        intermediate_job_path,
        final_object_path,
        final_object_type,
        email_address,
        recipient_type
    FROM direct_scheduled
    WHERE email_address IS NOT NULL
    
    UNION ALL
    
    SELECT 
        parent_job_path,
        intermediate_job_path,
        final_object_path,
        final_object_type,
        email_address,
        recipient_type
    FROM indirect_parent_recipients
    
    UNION ALL
    
    SELECT 
        parent_job_path,
        intermediate_job_path,
        final_object_path,
        final_object_type,
        email_address,
        recipient_type
    FROM indirect_child_recipients
),
all_relationships AS (
    -- All relationships (with or without recipients)
    SELECT 
        parent_job_path,
        intermediate_job_path,
        final_object_path,
        final_object_type
    FROM direct_scheduled
    
    UNION
    
    SELECT 
        parent_job_path,
        intermediate_job_path,
        final_object_path,
        final_object_type
    FROM indirect_relationships
)
SELECT 
    ar.final_object_path,
    ar.final_object_type,
    ar.parent_job_path,
    ar.intermediate_job_path,
    -- Aggregate all recipients from all steps in the chain (combines toAddress and ccAddress)
    CASE 
        WHEN COUNT(DISTINCT allr.email_address) > 0 
        THEN string_agg(DISTINCT allr.email_address, ', ' ORDER BY allr.email_address)
        ELSE NULL
    END AS all_recipients,
    COUNT(DISTINCT allr.email_address) AS recipient_count
FROM all_relationships ar
LEFT JOIN all_recipients allr
    ON ar.parent_job_path = allr.parent_job_path
    AND COALESCE(ar.intermediate_job_path, '') = COALESCE(allr.intermediate_job_path, '')
    AND ar.final_object_path = allr.final_object_path
GROUP BY 
    ar.final_object_path,
    ar.final_object_type,
    ar.parent_job_path,
    ar.intermediate_job_path
ORDER BY 
    ar.final_object_type,
    ar.final_object_path,
    ar.parent_job_path,
    ar.intermediate_job_path;

