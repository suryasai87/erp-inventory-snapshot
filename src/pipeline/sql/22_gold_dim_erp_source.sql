-- erp_inv_gold.dim_erp_source: ref_source_system + internal org count (dim_org without consignment branches) +
-- latest complete extract date. Materialised as a table (not a view) so it can be served from Lakebase.
INSERT OVERWRITE ${gold}.dim_erp_source
WITH
complete AS (
  SELECT m.source_system, m.extract_date
  FROM ${bronze}.extract_manifest m
  JOIN ${gold}.ref_source_system rs ON rs.source_system = m.source_system
  GROUP BY m.source_system, m.extract_date, rs.platform
  HAVING count(DISTINCT m.table_name) = CASE rs.platform
    WHEN 'JDE_E1' THEN ${n_tables_JDE_E1}
    WHEN 'ORACLE_EBS' THEN ${n_tables_ORACLE_EBS}
    WHEN 'SAP_S4' THEN ${n_tables_SAP_S4} END
),
latest AS (
  SELECT c.source_system, max(c.extract_date) AS latest_extract_date
  FROM complete c
  GROUP BY c.source_system
),
orgs AS (
  SELECT o.source_system, count(*) AS org_count
  FROM ${silver}.dim_org o
  WHERE o.org_type <> 'CONSIGNMENT'
  GROUP BY o.source_system
)
SELECT
  rs.source_system AS source_system,
  rs.source_name AS source_name,
  rs.platform AS platform,
  rs.release AS release,
  rs.region AS region,
  CAST(coalesce(o.org_count, 0) AS INT) AS org_count,
  l.latest_extract_date AS latest_extract_date,
  rs.sort_order AS sort_order
FROM ${gold}.ref_source_system rs
LEFT JOIN orgs o ON o.source_system = rs.source_system
LEFT JOIN latest l ON l.source_system = rs.source_system
