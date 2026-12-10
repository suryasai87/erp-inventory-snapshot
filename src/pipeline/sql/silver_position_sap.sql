-- SAP S/4HANA (SAP_S4) → atomic positions. Contract §4 "SAP S/4HANA".
--   batch rule: batch-managed material/plant (MARC.XCHPF = 'X') takes stock from MCHB, otherwise from MARD — MARD
--   already holds the batch totals, so summing both would double count; stock-type columns unpivot to statuses
--   (ref_source_status_map SAP_STOCK_COLUMN); MARD.DISKZ = '2' turns AVAILABLE into NON_NETTABLE_LOCATION;
--   customer consignment from MSKU (SOBKZ 'W') → KNA1; MATNR / KUNNR / AUFNR lose their leading zeros (ALPHA);
--   cost MBEW STPRS / PEINH (VPRSV 'S') else VERPR / PEINH; currency T001W.BWKEY → T001K → T001.WAERS;
--   released, open production orders (AFPO × AUFK) add WIP_IN_PROCESS positions.
WITH
{{include _effective_extract.sql}},
e AS (
  SELECT * FROM eff WHERE platform = 'SAP_S4'
),
marc AS (
  SELECT e.snapshot_date, mc._source_system AS source_system, mc.MATNR AS matnr, mc.WERKS AS werks,
         coalesce(trim(mc.XCHPF), '') AS xchpf
  FROM ${bronze}.sap_marc mc
  JOIN e ON mc._source_system = e.source_system AND mc._extract_date = e.effective_extract_date
),
mara AS (
  SELECT e.snapshot_date, ma._source_system AS source_system, ma.MATNR AS matnr, trim(ma.MTART) AS mtart,
         trim(ma.MEINS) AS uom
  FROM ${bronze}.sap_mara ma
  JOIN e ON ma._source_system = e.source_system AND ma._extract_date = e.effective_extract_date
),
mard AS (
  SELECT e.snapshot_date, e.effective_extract_date, md._source_system AS source_system, md.MATNR AS matnr,
         md.WERKS AS werks, md.LGORT AS lgort, coalesce(trim(md.DISKZ), '') AS diskz,
         md.LABST AS labst, md.INSME AS insme, md.SPEME AS speme, md.UMLME AS umlme, md.EINME AS einme,
         md.RETME AS retme
  FROM ${bronze}.sap_mard md
  JOIN e ON md._source_system = e.source_system AND md._extract_date = e.effective_extract_date
),
mchb AS (
  SELECT e.snapshot_date, e.effective_extract_date, mb._source_system AS source_system, mb.MATNR AS matnr,
         mb.WERKS AS werks, mb.LGORT AS lgort, mb.CHARG AS charg,
         mb.CLABS AS clabs, mb.CINSM AS cinsm, mb.CSPEM AS cspem, mb.CUMLM AS cumlm, mb.CEINM AS ceinm,
         mb.CRETM AS cretm
  FROM ${bronze}.sap_mchb mb
  JOIN e ON mb._source_system = e.source_system AND mb._extract_date = e.effective_extract_date
),
mch1 AS (
  SELECT e.snapshot_date, m1._source_system AS source_system, m1.MATNR AS matnr, m1.CHARG AS charg,
         m1.VFDAT AS vfdat
  FROM ${bronze}.sap_mch1 m1
  JOIN e ON m1._source_system = e.source_system AND m1._extract_date = e.effective_extract_date
),
msku AS (
  SELECT e.snapshot_date, e.effective_extract_date, mk._source_system AS source_system, mk.MATNR AS matnr,
         mk.WERKS AS werks, coalesce(mk.CHARG, '') AS charg, mk.KUNNR AS kunnr,
         mk.KULAB AS kulab, mk.KUINS AS kuins, mk.KUEIN AS kuein
  FROM ${bronze}.sap_msku mk
  JOIN e ON mk._source_system = e.source_system AND mk._extract_date = e.effective_extract_date
  WHERE trim(mk.SOBKZ) = 'W'
),
kna1 AS (
  SELECT e.snapshot_date, kn._source_system AS source_system, kn.KUNNR AS kunnr
  FROM ${bronze}.sap_kna1 kn
  JOIN e ON kn._source_system = e.source_system AND kn._extract_date = e.effective_extract_date
),
mbew AS (
  SELECT e.snapshot_date, mw._source_system AS source_system, mw.MATNR AS matnr, mw.BWKEY AS bwkey,
         CASE WHEN trim(mw.VPRSV) = 'S' THEN mw.STPRS ELSE mw.VERPR END / mw.PEINH AS unit_price
  FROM ${bronze}.sap_mbew mw
  JOIN e ON mw._source_system = e.source_system AND mw._extract_date = e.effective_extract_date
  WHERE coalesce(trim(mw.BWTAR), '') = ''
),
plants AS (
  SELECT e.snapshot_date, tw._source_system AS source_system, tw.WERKS AS werks, tw.BWKEY AS bwkey
  FROM ${bronze}.sap_t001w tw
  JOIN e ON tw._source_system = e.source_system AND tw._extract_date = e.effective_extract_date
),
valuation_areas AS (
  SELECT e.snapshot_date, tk._source_system AS source_system, tk.BWKEY AS bwkey, tk.BUKRS AS bukrs
  FROM ${bronze}.sap_t001k tk
  JOIN e ON tk._source_system = e.source_system AND tk._extract_date = e.effective_extract_date
),
company_codes AS (
  SELECT e.snapshot_date, tc._source_system AS source_system, tc.BUKRS AS bukrs, trim(tc.WAERS) AS currency_code
  FROM ${bronze}.sap_t001 tc
  JOIN e ON tc._source_system = e.source_system AND tc._extract_date = e.effective_extract_date
),
orders AS (
  SELECT e.snapshot_date, e.effective_extract_date, po._source_system AS source_system, po.AUFNR AS aufnr,
         po.MATNR AS matnr, po.PWERK AS werks, greatest(po.PSMNG - po.WEMNG - po.PSAMG, 0) AS qty
  FROM ${bronze}.sap_afpo po
  JOIN e ON po._source_system = e.source_system AND po._extract_date = e.effective_extract_date
  JOIN ${bronze}.sap_aufk ak
    ON ak._source_system = po._source_system AND ak._extract_date = po._extract_date AND ak.AUFNR = po.AUFNR
  WHERE trim(ak.AUTYP) = '10' AND trim(ak.PHAS1) = 'X' AND coalesce(trim(ak.PHAS2), '') = ''
    AND coalesce(trim(ak.PHAS3), '') = '' AND coalesce(trim(ak.LOEKZ), '') = ''
),
storage_stock AS (
  -- not batch managed: storage-location stock (MARD)
  SELECT d.snapshot_date, d.effective_extract_date, d.source_system, d.matnr, d.werks, d.lgort AS location_code,
         '' AS charg, d.diskz, u.stock_column, u.qty, 'INTERNAL' AS holding_type, CAST(NULL AS STRING) AS kunnr,
         false AS is_wip_order
  FROM mard d
  JOIN marc c ON c.snapshot_date = d.snapshot_date AND c.source_system = d.source_system
             AND c.matnr = d.matnr AND c.werks = d.werks AND c.xchpf <> 'X'
  LATERAL VIEW stack(6, 'LABST', d.labst, 'INSME', d.insme, 'SPEME', d.speme, 'UMLME', d.umlme,
                     'EINME', d.einme, 'RETME', d.retme) u AS stock_column, qty
),
batch_stock AS (
  -- batch managed: batch stock (MCHB); the storage location's MRP indicator still comes from MARD
  SELECT b.snapshot_date, b.effective_extract_date, b.source_system, b.matnr, b.werks, b.lgort AS location_code,
         b.charg, coalesce(d.diskz, '') AS diskz, u.stock_column, u.qty, 'INTERNAL' AS holding_type,
         CAST(NULL AS STRING) AS kunnr, false AS is_wip_order
  FROM mchb b
  JOIN marc c ON c.snapshot_date = b.snapshot_date AND c.source_system = b.source_system
             AND c.matnr = b.matnr AND c.werks = b.werks AND c.xchpf = 'X'
  LEFT JOIN mard d ON d.snapshot_date = b.snapshot_date AND d.source_system = b.source_system
                  AND d.matnr = b.matnr AND d.werks = b.werks AND d.lgort = b.lgort
  LATERAL VIEW stack(6, 'CLABS', b.clabs, 'CINSM', b.cinsm, 'CSPEM', b.cspem, 'CUMLM', b.cumlm,
                     'CEINM', b.ceinm, 'CRETM', b.cretm) u AS stock_column, qty
),
consignment_stock AS (
  -- special stock at customer (MSKU SOBKZ 'W')
  SELECT k.snapshot_date, k.effective_extract_date, k.source_system, k.matnr, k.werks,
         concat('CSG-', CASE WHEN k.kunnr RLIKE '^[0-9]+$' THEN coalesce(nullif(regexp_replace(k.kunnr, '^0+', ''), ''), '0')
                             ELSE trim(k.kunnr) END) AS location_code,
         k.charg, '' AS diskz, u.stock_column, u.qty, 'CUSTOMER_CONSIGNMENT' AS holding_type, k.kunnr,
         false AS is_wip_order
  FROM msku k
  LATERAL VIEW stack(3, 'KULAB', k.kulab, 'KUINS', k.kuins, 'KUEIN', k.kuein) u AS stock_column, qty
),
order_stock AS (
  SELECT o.snapshot_date, o.effective_extract_date, o.source_system, o.matnr, o.werks,
         concat('WO:', coalesce(nullif(regexp_replace(o.aufnr, '^0+', ''), ''), '0')) AS location_code,
         '' AS charg, '' AS diskz, 'PSMNG-WEMNG-PSAMG' AS stock_column, o.qty, 'INTERNAL' AS holding_type,
         CAST(NULL AS STRING) AS kunnr, true AS is_wip_order
  FROM orders o
),
pos AS (
  SELECT * FROM storage_stock
  UNION ALL SELECT * FROM batch_stock
  UNION ALL SELECT * FROM consignment_stock
  UNION ALL SELECT * FROM order_stock
),
resolved AS (
  SELECT
    p.*,
    CASE WHEN p.matnr RLIKE '^[0-9]+$' THEN coalesce(nullif(regexp_replace(p.matnr, '^0+', ''), ''), '0')
         ELSE trim(p.matnr) END AS item_id,
    CASE WHEN p.kunnr IS NULL OR cus.kunnr IS NULL THEN CAST(NULL AS STRING)
         WHEN p.kunnr RLIKE '^[0-9]+$' THEN coalesce(nullif(regexp_replace(p.kunnr, '^0+', ''), ''), '0')
         ELSE trim(p.kunnr) END AS source_customer_id,
    mat.uom,
    cm.inventory_category AS item_category,
    CAST(val.unit_price AS DECIMAL(18, 6)) AS unit_cost_local,
    bk.currency_code,
    CASE WHEN p.charg <> '' THEN bat.vfdat END AS lot_expiry_date,
    sm.stock_status AS base_status,
    lm.stock_status AS location_status
  FROM pos p
  LEFT JOIN mara mat ON mat.snapshot_date = p.snapshot_date AND mat.source_system = p.source_system AND mat.matnr = p.matnr
  LEFT JOIN ${gold}.ref_item_category_map cm
    ON cm.source_system = p.source_system AND cm.source_attribute = 'MTART' AND cm.source_value = mat.mtart
  LEFT JOIN plants pl ON pl.snapshot_date = p.snapshot_date AND pl.source_system = p.source_system AND pl.werks = p.werks
  LEFT JOIN mbew val ON val.snapshot_date = p.snapshot_date AND val.source_system = p.source_system
                   AND val.matnr = p.matnr AND val.bwkey = pl.bwkey
  LEFT JOIN valuation_areas va ON va.snapshot_date = p.snapshot_date AND va.source_system = p.source_system
                              AND va.bwkey = pl.bwkey
  LEFT JOIN company_codes bk ON bk.snapshot_date = p.snapshot_date AND bk.source_system = p.source_system
                            AND bk.bukrs = va.bukrs
  LEFT JOIN mch1 bat ON bat.snapshot_date = p.snapshot_date AND bat.source_system = p.source_system
                   AND bat.matnr = p.matnr AND bat.charg = p.charg
  LEFT JOIN kna1 cus ON cus.snapshot_date = p.snapshot_date AND cus.source_system = p.source_system AND cus.kunnr = p.kunnr
  LEFT JOIN ${gold}.ref_source_status_map sm
    ON sm.source_system = p.source_system AND sm.code_type = 'SAP_STOCK_COLUMN' AND sm.source_code = p.stock_column
  LEFT JOIN ${gold}.ref_source_status_map lm
    ON lm.source_system = p.source_system AND lm.code_type = 'SAP_SLOC_MRP_INDICATOR' AND lm.source_code = p.diskz
  WHERE p.qty <> 0
),
conformed AS (
  SELECT
    r.*,
    CASE WHEN r.is_wip_order THEN 'WIP_IN_PROCESS'
         WHEN r.lot_expiry_date < r.snapshot_date THEN 'EXPIRED'
         WHEN r.location_status IS NOT NULL AND pl.precedence < pb.precedence THEN r.location_status
         ELSE r.base_status END AS stock_status
  FROM resolved r
  LEFT JOIN precedence pb ON pb.stock_status = r.base_status
  LEFT JOIN precedence pl ON pl.stock_status = r.location_status
)
SELECT
  x.snapshot_date AS snapshot_date,
  sha2(concat_ws('|', x.source_system, x.werks, x.location_code, x.item_id, x.charg, x.stock_column,
                 coalesce(x.source_customer_id, '')), 256) AS position_id,
  x.source_system AS source_system,
  'SAP_S4' AS platform,
  x.werks AS org_code,
  x.location_code AS location_code,
  x.item_id AS source_item_id,
  concat(x.source_system, '|', x.item_id) AS item_key,
  x.charg AS lot_number,
  x.lot_expiry_date AS lot_expiry_date,
  x.holding_type AS holding_type,
  x.source_customer_id AS source_customer_id,
  CASE WHEN x.holding_type = 'INTERNAL' THEN concat(x.source_system, '|INTERNAL')
       WHEN x.source_customer_id IS NULL THEN concat(x.source_system, '|UNRESOLVED')
       ELSE concat(x.source_system, '|', x.source_customer_id) END AS customer_key,
  CASE WHEN x.is_wip_order THEN 'WIP' ELSE x.item_category END AS inventory_category,
  x.stock_status AS stock_status,
  CASE WHEN x.stock_status = 'NON_NETTABLE_LOCATION' THEN concat(x.stock_column, ' DISKZ ', x.diskz)
       ELSE x.stock_column END AS source_status_code,
  CAST(x.qty AS DECIMAL(18, 4)) AS qty,
  x.uom AS uom,
  x.unit_cost_local AS unit_cost_local,
  x.currency_code AS currency_code,
  CAST(f.rate AS DECIMAL(18, 8)) AS fx_rate_to_usd,
  CAST(round(CAST(x.qty AS DECIMAL(11, 4)) * CAST(x.unit_cost_local AS DECIMAL(15, 6)) * CAST(f.rate AS DECIMAL(9, 8)), 2)
       AS DECIMAL(18, 2)) AS value_usd,
  x.effective_extract_date AS effective_extract_date,
  x.effective_extract_date < x.snapshot_date AS is_carried_forward
FROM conformed x
LEFT JOIN fx f ON f.snapshot_date = x.snapshot_date AND f.currency_code = x.currency_code
