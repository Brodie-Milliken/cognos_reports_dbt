-- Intermediate model: Combined report runs from all sources
-- Combines data from audit logs, admin console, and scheduled jobs
-- Uses clean_cognos_path() to normalize paths for joining across sources

CREATE OR REPLACE VIEW int_report_runs_combined AS
WITH audit_with_cleaned_paths AS (
    -- Clean paths from audit data for joining
    SELECT 
        clean_cognos_path(report_path) AS cleaned_report_path,
        report_type,
        users AS users_manual_run,
        total_run_count AS total_run_count_audit
    FROM stg_report_runs_by_user_audit
    WHERE report_path IS NOT NULL
      AND report_type != 'Agent'
      AND clean_cognos_path(report_path) NOT LIKE 'My Folders%'
      AND report_path NOT LIKE '%My Folders%'
),
job_with_cleaned_paths AS (
    -- Clean paths from job data for joining
    SELECT 
        clean_cognos_path(final_object_path) AS cleaned_final_object_path,
        final_object_type,
        clean_cognos_path(parent_job_path) AS parent_job_path,
        all_recipients AS emailed_recipients
    FROM stg_report_runs_by_job
    WHERE final_object_path IS NOT NULL
      AND final_object_type != 'Agent'
      AND clean_cognos_path(final_object_path) NOT LIKE 'My Folders%'
      AND final_object_path NOT LIKE '%My Folders%'
),
admin_with_cleaned_paths AS (
    -- Clean paths from admin console data for joining
    -- Note: admin console paths are already formatted, but we clean them for consistency
    SELECT 
        clean_cognos_path(report_path) AS cleaned_report_path,
        report_type,
        users AS users_admin_console,
        total_run_count AS total_run_count_admin
    FROM stg_report_runs_by_user_admin_console
    WHERE report_path IS NOT NULL
      AND report_type != 'Agent'
      AND clean_cognos_path(report_path) NOT LIKE 'My Folders%'
      AND report_path NOT LIKE '%My Folders%'
),
audit_job_combined AS (
    -- First join: Audit data FULL OUTER JOIN Job data
    SELECT 
        COALESCE(a.cleaned_report_path, j.cleaned_final_object_path) AS report_path,
        COALESCE(a.report_type, j.final_object_type) AS report_type,
        a.users_manual_run,
        a.total_run_count_audit,
        j.emailed_recipients,
        j.parent_job_path
    FROM audit_with_cleaned_paths a
    FULL OUTER JOIN job_with_cleaned_paths j
        ON a.cleaned_report_path = j.cleaned_final_object_path
        AND COALESCE(a.report_type, '') = COALESCE(j.final_object_type, '')
),
all_combined AS (
    -- Combine audit and admin console data
    SELECT 
        COALESCE(ajc.report_path, admin.cleaned_report_path) AS report_path,
        COALESCE(ajc.report_type, admin.report_type) AS report_type,
        ajc.users_manual_run,
        admin.users_admin_console,
        ajc.total_run_count_audit,
        admin.total_run_count_admin,
        ajc.emailed_recipients,
        ajc.parent_job_path
    FROM audit_job_combined ajc
    FULL OUTER JOIN admin_with_cleaned_paths admin
        ON ajc.report_path = admin.cleaned_report_path
        AND COALESCE(ajc.report_type, '') = COALESCE(admin.report_type, '')
),
combined_users_expanded AS (
    -- Expand and combine users from both sources
    SELECT 
        report_path,
        report_type,
        TRIM(user_name) AS user_name,
        total_run_count_audit,
        total_run_count_admin,
        emailed_recipients,
        parent_job_path
    FROM all_combined
    CROSS JOIN unnest(string_split(COALESCE(users_manual_run, ''), ', ')) AS t1(user_name)
    WHERE users_manual_run IS NOT NULL AND users_manual_run != '' AND TRIM(user_name) != ''
    
    UNION
    
    SELECT 
        report_path,
        report_type,
        TRIM(user_name) AS user_name,
        total_run_count_audit,
        total_run_count_admin,
        emailed_recipients,
        parent_job_path
    FROM all_combined
    CROSS JOIN unnest(string_split(COALESCE(users_admin_console, ''), ', ')) AS t2(user_name)
    WHERE users_admin_console IS NOT NULL AND users_admin_console != '' AND TRIM(user_name) != ''
)
SELECT 
    ac.report_path,
    ac.report_type,
    -- Combined manual run and admin console users (deduplicated)
    CASE 
        WHEN COUNT(DISTINCT cue.user_name) > 0 
        THEN string_agg(DISTINCT cue.user_name, ', ' ORDER BY cue.user_name)
        ELSE NULL
    END AS manual_users,
    COALESCE(ac.total_run_count_audit, 0) + COALESCE(ac.total_run_count_admin, 0) AS total_run_count,
    ac.emailed_recipients,
    ac.parent_job_path
FROM all_combined ac
LEFT JOIN combined_users_expanded cue
    ON ac.report_path = cue.report_path
    AND COALESCE(ac.report_type, '') = COALESCE(cue.report_type, '')
WHERE COALESCE(ac.report_type, '') != 'Agent'
  AND COALESCE(ac.report_path, '') NOT LIKE 'My Folders%'
GROUP BY 
    ac.report_path,
    ac.report_type,
    ac.total_run_count_audit,
    ac.total_run_count_admin,
    ac.emailed_recipients,
    ac.parent_job_path
ORDER BY 
    ac.report_type,
    ac.report_path;

