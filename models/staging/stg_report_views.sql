-- Staging model: Extract report view information from cstore metadata tables
-- Finds report views by looking at reference tables that link to reports
-- Joins CMOBJECTS, CMOBJNAMES_BASE, CMOBJPROPS7, and reference tables
-- to get report view CMID, name, XML specification, and parent report relationship
-- Note: Report views reference their parent reports via CMREF* tables
-- Optimized for memory: Pre-filters, early filtering, no ORDER BY in view

CREATE OR REPLACE VIEW stg_report_views AS
WITH reports AS (
    -- Pre-filter reports once (CLASSID = 10) for efficient joins
    SELECT DISTINCT
        CAST(o.CMID AS VARCHAR) AS report_cmid
    FROM base.CMOBJECTS o
    WHERE o.CLASSID = 10  -- CLASSID 10 = report
        AND o.DISABLED IS NULL
),
valid_props7 AS (
    -- Pre-filter CMOBJPROPS7 to only valid rows (reduces memory for XML join)
    SELECT 
        CAST(CMID AS VARCHAR) AS cmid,
        SPEC
    FROM base.CMOBJPROPS7
    WHERE CMID IS NOT NULL
        AND TRIM(CMID) != ''
        AND CMID NOT LIKE '%<%'  -- Exclude XML-like content in CMID
        AND LENGTH(TRIM(CMID)) < 50  -- Exclude very long CMID values
),
report_view_references AS (
    -- Find report views from reference tables that point to reports
    -- Use UNION ALL then DISTINCT to reduce intermediate memory
    SELECT DISTINCT
        CAST(r.CMID AS VARCHAR) AS report_view_cmid,
        CAST(r.REFCMID AS VARCHAR) AS parent_report_cmid
    FROM (
        SELECT CMID, REFCMID FROM base.CMREFNOORD2
        UNION ALL
        SELECT CMID, REFCMID FROM base.CMREFORD2
        UNION ALL
        SELECT CMID, REFCMID FROM base.CMREFNOORD1
        UNION ALL
        SELECT CMID, REFCMID FROM base.CMREFORD1
    ) r
    INNER JOIN reports rep
        ON CAST(r.REFCMID AS VARCHAR) = rep.report_cmid
),
parent_reports AS (
    -- Get parent report names (reused from reports CTE)
    SELECT DISTINCT
        rep.report_cmid AS parent_report_cmid,
        n.NAME AS parent_report_name
    FROM reports rep
    INNER JOIN base.CMOBJNAMES_BASE n
        ON rep.report_cmid = CAST(n.CMID AS VARCHAR)
        AND n.ISDEFAULT = 1
    WHERE n.NAME IS NOT NULL
        AND n.NAME != ''
)
SELECT 
    CAST(o.CMID AS VARCHAR) AS report_view_cmid,
    n.NAME AS report_view_name,
    rvr.parent_report_cmid,
    pr.parent_report_name,
    vp7.SPEC AS xml_file
FROM report_view_references rvr
INNER JOIN base.CMOBJECTS o
    ON rvr.report_view_cmid = CAST(o.CMID AS VARCHAR)
    AND o.DISABLED IS NULL
INNER JOIN base.CMOBJNAMES_BASE n
    ON o.CMID = n.CMID
    AND n.ISDEFAULT = 1
    AND n.NAME IS NOT NULL
    AND n.NAME != ''
LEFT JOIN parent_reports pr
    ON rvr.parent_report_cmid = pr.parent_report_cmid
LEFT JOIN valid_props7 vp7
    ON rvr.report_view_cmid = vp7.cmid;

