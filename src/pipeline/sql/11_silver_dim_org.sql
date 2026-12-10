-- erp_inv_silver.dim_org: type-1 view of the latest complete extract per source.
--   JDE: inventory business units (F0006 MCSTYL 'IS'); MCRP01 PLT/DC/CSG → PLANT/DC/CONSIGNMENT; country from the
--        BU's address number (F0116); currency from the company (F0010).
--   Oracle: ORG_ORGANIZATION_DEFINITIONS; currency from the ledger. The contract's org extract carries no org type or
--        country column: type is read from the organization name ('Distribution' ⇒ DC), country stays NULL.
--   SAP: T001W (LAND1); currency T001K → T001; type from NAME1 ('Distribution' ⇒ DC).
INSERT OVERWRITE ${silver}.dim_org
WITH
latest AS (
  SELECT m.source_system, max(m.extract_date) AS extract_date
  FROM ${bronze}.extract_manifest m
  GROUP BY m.source_system
),
jde AS (
  SELECT bu._source_system AS source_system, trim(bu.MCMCU) AS org_code, trim(bu.MCDL01) AS org_name,
         CASE trim(bu.MCRP01) WHEN 'PLT' THEN 'PLANT' WHEN 'DC' THEN 'DC' WHEN 'CSG' THEN 'CONSIGNMENT' END AS org_type,
         trim(cc.CCCRCD) AS currency_code, trim(al.ALCTR) AS country
  FROM ${bronze}.jde_f0006 bu
  JOIN latest l ON l.source_system = bu._source_system AND l.extract_date = bu._extract_date
  LEFT JOIN ${bronze}.jde_f0010 cc
    ON cc._source_system = bu._source_system AND cc._extract_date = bu._extract_date AND cc.CCCO = bu.MCCO
  LEFT JOIN ${bronze}.jde_f0116 al
    ON al._source_system = bu._source_system AND al._extract_date = bu._extract_date AND al.ALAN8 = bu.MCAN8
  WHERE trim(bu.MCSTYL) = 'IS'
),
ora AS (
  SELECT od._source_system AS source_system, od.organization_code AS org_code, od.organization_name AS org_name,
         CASE WHEN od.organization_name LIKE '%Distribution%' THEN 'DC' ELSE 'PLANT' END AS org_type,
         gl.currency_code, CAST(NULL AS STRING) AS country
  FROM ${bronze}.ora_org_organization_definitions od
  JOIN latest l ON l.source_system = od._source_system AND l.extract_date = od._extract_date
  LEFT JOIN ${bronze}.ora_gl_ledgers gl
    ON gl._source_system = od._source_system AND gl._extract_date = od._extract_date AND gl.ledger_id = od.set_of_books_id
),
sap AS (
  SELECT tw._source_system AS source_system, tw.WERKS AS org_code, tw.NAME1 AS org_name,
         CASE WHEN tw.NAME1 LIKE '%Distribution%' THEN 'DC' ELSE 'PLANT' END AS org_type,
         trim(tc.WAERS) AS currency_code, trim(tw.LAND1) AS country
  FROM ${bronze}.sap_t001w tw
  JOIN latest l ON l.source_system = tw._source_system AND l.extract_date = tw._extract_date
  LEFT JOIN ${bronze}.sap_t001k tk
    ON tk._source_system = tw._source_system AND tk._extract_date = tw._extract_date AND tk.BWKEY = tw.BWKEY
  LEFT JOIN ${bronze}.sap_t001 tc
    ON tc._source_system = tw._source_system AND tc._extract_date = tw._extract_date AND tc.BUKRS = tk.BUKRS
),
orgs AS (
  SELECT * FROM jde
  UNION ALL SELECT * FROM ora
  UNION ALL SELECT * FROM sap
)
SELECT
  concat(o.source_system, '|', o.org_code) AS org_key,
  o.source_system AS source_system,
  o.org_code AS org_code,
  o.org_name AS org_name,
  o.org_type AS org_type,
  o.currency_code AS currency_code,
  o.country AS country
FROM orgs o
