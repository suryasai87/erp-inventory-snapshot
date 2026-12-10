-- erp_inv_gold.dim_customer: type-1 customer master from each source's latest extract, plus the two members every
-- ERP has: <SRC>|INTERNAL (company-held stock) and <SRC>|UNRESOLVED (consignment location without a resolvable
-- customer). No ERP extract in the contract carries a customer class, so customer_type is read from the name
-- (surgery / surgical center ⇒ ASC, distribution / surgical supply ⇒ DISTRIBUTOR, else HOSPITAL).
INSERT OVERWRITE ${gold}.dim_customer
WITH
latest AS (
  SELECT m.source_system, max(m.extract_date) AS extract_date
  FROM ${bronze}.extract_manifest m
  GROUP BY m.source_system
),
jde AS (
  SELECT ab._source_system AS source_system, CAST(ab.ABAN8 AS STRING) AS source_customer_id,
         trim(ab.ABALPH) AS customer_name, trim(al.ALCTY1) AS city, trim(al.ALCTR) AS country
  FROM ${bronze}.jde_f0101 ab
  JOIN latest l ON l.source_system = ab._source_system AND l.extract_date = ab._extract_date
  LEFT JOIN ${bronze}.jde_f0116 al
    ON al._source_system = ab._source_system AND al._extract_date = ab._extract_date AND al.ALAN8 = ab.ABAN8
  WHERE trim(ab.ABAT1) = 'C'
),
ora AS (
  SELECT ca._source_system AS source_system, trim(ca.account_number) AS source_customer_id,
         trim(hp.party_name) AS customer_name, trim(hp.city) AS city, trim(hp.country) AS country
  FROM ${bronze}.ora_hz_cust_accounts ca
  JOIN latest l ON l.source_system = ca._source_system AND l.extract_date = ca._extract_date
  LEFT JOIN ${bronze}.ora_hz_parties hp
    ON hp._source_system = ca._source_system AND hp._extract_date = ca._extract_date AND hp.party_id = ca.party_id
),
sap AS (
  SELECT kn._source_system AS source_system,
         CASE WHEN kn.KUNNR RLIKE '^[0-9]+$' THEN coalesce(nullif(regexp_replace(kn.KUNNR, '^0+', ''), ''), '0')
              ELSE trim(kn.KUNNR) END AS source_customer_id,
         trim(kn.NAME1) AS customer_name, trim(kn.ORT01) AS city, trim(kn.LAND1) AS country
  FROM ${bronze}.sap_kna1 kn
  JOIN latest l ON l.source_system = kn._source_system AND l.extract_date = kn._extract_date
),
customers AS (
  SELECT * FROM jde
  UNION ALL SELECT * FROM ora
  UNION ALL SELECT * FROM sap
),
members AS (
  SELECT
    concat(c.source_system, '|', c.source_customer_id) AS customer_key,
    c.source_system,
    c.source_customer_id,
    c.customer_name,
    c.city,
    c.country,
    CASE WHEN upper(c.customer_name) LIKE '%SURGERY CENT%' OR upper(c.customer_name) LIKE '%SURGICAL CENT%' THEN 'ASC'
         WHEN upper(c.customer_name) LIKE '%DISTRIBUT%' OR upper(c.customer_name) LIKE '%SURGICAL SUPP%' THEN 'DISTRIBUTOR'
         ELSE 'HOSPITAL' END AS customer_type
  FROM customers c
  UNION ALL
  SELECT concat(rs.source_system, '|INTERNAL'), rs.source_system, CAST(NULL AS STRING), 'Company-held (internal)',
         CAST(NULL AS STRING), CAST(NULL AS STRING), 'INTERNAL'
  FROM ${gold}.ref_source_system rs
  UNION ALL
  SELECT concat(rs.source_system, '|UNRESOLVED'), rs.source_system, CAST(NULL AS STRING),
         'Unresolved consignment location', CAST(NULL AS STRING), CAST(NULL AS STRING), 'UNRESOLVED'
  FROM ${gold}.ref_source_system rs
)
SELECT
  mb.customer_key AS customer_key,
  mb.source_system AS source_system,
  mb.source_customer_id AS source_customer_id,
  mb.customer_name AS customer_name,
  mb.city AS city,
  mb.country AS country,
  mb.customer_type AS customer_type,
  cx.global_customer_id AS global_customer_id,
  cx.global_customer_name AS global_customer_name
FROM members mb
LEFT JOIN ${gold}.ref_customer_xref cx
  ON cx.source_system = mb.source_system AND cx.source_customer_id = mb.source_customer_id
