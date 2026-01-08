-- Staging model: Extract report information from cstore metadata tables
-- Joins CMOBJECTS, CMOBJNAMES_BASE, and CMOBJPROPS7
-- to get report CMID, name, and XML specification
-- Note: CMID is kept as string to avoid conversion issues with corrupted data
-- Report path will be extracted from XML in the intermediate table

CREATE OR REPLACE VIEW stg_reports AS
SELECT 
    CAST(o.CMID AS VARCHAR) AS CMID,
    n.NAME AS report_name,
    CASE 
        WHEN p7.SPEC IS NOT NULL AND p7.SPEC LIKE '%<modelPath>%' THEN
            TRIM(
                REGEXP_EXTRACT(
                    p7.SPEC,
                    '<modelPath>(.*?)</modelPath>',
                    1
                )
            )
        ELSE NULL
    END AS model_path,
    p7.SPEC AS xml_file
FROM base.CMOBJECTS o
INNER JOIN base.CMOBJNAMES_BASE n
    ON o.CMID = n.CMID
    AND n.ISDEFAULT = 1  -- Get default locale name
LEFT JOIN base.CMOBJPROPS7 p7
    ON CAST(o.CMID AS VARCHAR) = p7.CMID
WHERE o.CLASSID = 10  -- CLASSID 10 = report
    AND o.DISABLED IS NULL  -- Exclude disabled reports
    AND n.NAME IS NOT NULL
    AND n.NAME != ''
    -- Filter out rows where CMOBJPROPS7.CMID is clearly not a valid CMID (contains XML tags or excessive whitespace)
    AND (p7.CMID IS NULL OR (
        p7.CMID NOT LIKE '%<%'  -- Exclude rows with XML-like content in CMID
        AND LENGTH(TRIM(p7.CMID)) < 50  -- Exclude very long CMID values (likely corrupted)
        AND TRIM(p7.CMID) != ''  -- Exclude empty CMIDs
    ))
ORDER BY n.NAME;

