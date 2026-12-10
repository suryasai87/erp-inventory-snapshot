-- JD Edwards E1 (JDE_APAC, JDE_AMER, JDE_EMEA) → atomic positions. Contract §4 "JDE E1".
--   on hand F41021 per item × branch × location × lot; lot status from the lot master F4108 when the lot exists,
--   else F41021.LILOTS; quantities / costs carry implied decimals (ref_source_system); MCU is right-justified
--   CHAR(12) → trim before every join; Julian CYYDDD expiry; consignment branches (F0006.MCRP01 = 'CSG') resolve to
--   the customer in MCAN8 (F0101 ABAT1 = 'C'); cost ledger 07, level 2 (item × branch) else level 1 (blank COMCU);
--   open work orders (WASRST < '90') add WIP_IN_PROCESS positions.
WITH
{{include _effective_extract.sql}},
e AS (
  SELECT * FROM eff WHERE platform = 'JDE_E1'
),
f0006 AS (
  SELECT e.snapshot_date, bu._source_system AS source_system, trim(bu.MCMCU) AS mcu, bu.MCCO AS mcco,
         bu.MCAN8 AS mcan8, trim(bu.MCRP01) AS mcrp01
  FROM ${bronze}.jde_f0006 bu
  JOIN e ON bu._source_system = e.source_system AND bu._extract_date = e.effective_extract_date
),
f0010 AS (
  SELECT e.snapshot_date, cc._source_system AS source_system, cc.CCCO AS ccco, trim(cc.CCCRCD) AS currency_code
  FROM ${bronze}.jde_f0010 cc
  JOIN e ON cc._source_system = e.source_system AND cc._extract_date = e.effective_extract_date
),
f0101 AS (
  SELECT e.snapshot_date, ab._source_system AS source_system, ab.ABAN8 AS an8
  FROM ${bronze}.jde_f0101 ab
  JOIN e ON ab._source_system = e.source_system AND ab._extract_date = e.effective_extract_date
  WHERE trim(ab.ABAT1) = 'C'
),
f4101 AS (
  SELECT e.snapshot_date, im._source_system AS source_system, im.IMITM AS itm, trim(im.IMGLPT) AS glpt,
         trim(im.IMUOM1) AS uom
  FROM ${bronze}.jde_f4101 im
  JOIN e ON im._source_system = e.source_system AND im._extract_date = e.effective_extract_date
),
f4108 AS (
  SELECT e.snapshot_date, io._source_system AS source_system, io.IOITM AS itm, trim(io.IOMCU) AS mcu,
         trim(io.IOLOTN) AS lotn, trim(io.IOLOTS) AS lots, io.IOMMEJ AS mmej
  FROM ${bronze}.jde_f4108 io
  JOIN e ON io._source_system = e.source_system AND io._extract_date = e.effective_extract_date
),
f4105 AS (
  SELECT e.snapshot_date, co._source_system AS source_system, co.COITM AS itm, trim(co.COMCU) AS mcu,
         co.COUNCS AS councs
  FROM ${bronze}.jde_f4105 co
  JOIN e ON co._source_system = e.source_system AND co._extract_date = e.effective_extract_date
  WHERE trim(co.COLEDG) = '07'
),
branch AS (
  SELECT
    b.snapshot_date,
    b.source_system,
    b.mcu,
    c.currency_code,
    CASE WHEN b.mcrp01 = 'CSG' THEN 'CUSTOMER_CONSIGNMENT' ELSE 'INTERNAL' END AS holding_type,
    CASE WHEN b.mcrp01 = 'CSG' AND cu.an8 IS NOT NULL THEN CAST(b.mcan8 AS STRING) END AS source_customer_id
  FROM f0006 b
  LEFT JOIN f0010 c ON c.snapshot_date = b.snapshot_date AND c.source_system = b.source_system AND c.ccco = b.mcco
  LEFT JOIN f0101 cu ON cu.snapshot_date = b.snapshot_date AND cu.source_system = b.source_system
                    AND cu.an8 = b.mcan8 AND b.mcan8 <> 0
),
stock AS (
  SELECT e.snapshot_date, e.effective_extract_date, e.qty_decimals, e.cost_decimals,
         li._source_system AS source_system, li.LIITM AS itm, trim(li.LIMCU) AS mcu, trim(li.LILOCN) AS locn,
         trim(li.LILOTN) AS lotn, trim(li.LILOTS) AS lots_loc, li.LIPQOH AS raw_qty
  FROM ${bronze}.jde_f41021 li
  JOIN e ON li._source_system = e.source_system AND li._extract_date = e.effective_extract_date
),
work_orders AS (
  SELECT e.snapshot_date, e.effective_extract_date, e.qty_decimals, e.cost_decimals,
         wa._source_system AS source_system, wa.WAITM AS itm, trim(wa.WAMCU) AS mcu, wa.WADOCO AS doco,
         wa.WASRST AS srst, wa.WAUORG - wa.WASOQS - wa.WASOCN AS raw_qty
  FROM ${bronze}.jde_f4801 wa
  JOIN e ON wa._source_system = e.source_system AND wa._extract_date = e.effective_extract_date
  WHERE trim(wa.WASRST) < '90'
),
slices AS (
  SELECT
    s.snapshot_date, s.effective_extract_date, s.cost_decimals, s.source_system, s.mcu, s.locn, s.itm, s.lotn,
    CASE WHEN lm.itm IS NOT NULL THEN coalesce(lm.lots, '') ELSE coalesce(s.lots_loc, '') END AS status_code,
    CASE WHEN lm.mmej IS NULL OR lm.mmej = 0 THEN CAST(NULL AS DATE)
         ELSE date_add(make_date(1900 + CAST(floor(lm.mmej / 1000) AS INT), 1, 1), CAST(lm.mmej % 1000 AS INT) - 1)
    END AS lot_expiry_date,
    CAST(s.raw_qty AS DECIMAL(18, 0)) / CAST(power(10, s.qty_decimals) AS INT) AS qty,
    false AS is_wip_order
  FROM stock s
  LEFT JOIN f4108 lm
    ON lm.snapshot_date = s.snapshot_date AND lm.source_system = s.source_system AND lm.itm = s.itm
   AND lm.mcu = s.mcu AND lm.lotn = s.lotn AND s.lotn <> ''
  UNION ALL
  SELECT
    w.snapshot_date, w.effective_extract_date, w.cost_decimals, w.source_system, w.mcu,
    concat('WO:', CAST(w.doco AS STRING)), w.itm, '', concat('WASRST ', trim(w.srst)), CAST(NULL AS DATE),
    greatest(CAST(w.raw_qty AS DECIMAL(18, 0)) / CAST(power(10, w.qty_decimals) AS INT), 0), true
  FROM work_orders w
),
priced AS (
  SELECT
    sl.*,
    it.uom,
    br.holding_type,
    br.source_customer_id,
    br.currency_code,
    cm.inventory_category AS item_category,
    sm.stock_status AS base_status,
    CAST(CAST(coalesce(c2.councs, c1.councs) AS DECIMAL(18, 0)) / CAST(power(10, sl.cost_decimals) AS INT)
         AS DECIMAL(18, 6)) AS unit_cost_local
  FROM slices sl
  LEFT JOIN f4101 it ON it.snapshot_date = sl.snapshot_date AND it.source_system = sl.source_system AND it.itm = sl.itm
  LEFT JOIN branch br ON br.snapshot_date = sl.snapshot_date AND br.source_system = sl.source_system AND br.mcu = sl.mcu
  LEFT JOIN f4105 c2 ON c2.snapshot_date = sl.snapshot_date AND c2.source_system = sl.source_system
                    AND c2.itm = sl.itm AND c2.mcu = sl.mcu
  LEFT JOIN f4105 c1 ON c1.snapshot_date = sl.snapshot_date AND c1.source_system = sl.source_system
                    AND c1.itm = sl.itm AND c1.mcu = ''
  LEFT JOIN ${gold}.ref_item_category_map cm
    ON cm.source_system = sl.source_system AND cm.source_attribute = 'IMGLPT' AND cm.source_value = it.glpt
  LEFT JOIN ${gold}.ref_source_status_map sm
    ON sm.source_system = sl.source_system AND sm.code_type = 'JDE_LOT_STATUS' AND sm.source_code = sl.status_code
)
SELECT
  x.snapshot_date AS snapshot_date,
  sha2(concat_ws('|', x.source_system, x.mcu, x.locn, CAST(x.itm AS STRING), x.lotn, x.status_code,
                 coalesce(x.source_customer_id, '')), 256) AS position_id,
  x.source_system AS source_system,
  'JDE_E1' AS platform,
  x.mcu AS org_code,
  x.locn AS location_code,
  CAST(x.itm AS STRING) AS source_item_id,
  concat(x.source_system, '|', CAST(x.itm AS STRING)) AS item_key,
  x.lotn AS lot_number,
  x.lot_expiry_date AS lot_expiry_date,
  x.holding_type AS holding_type,
  x.source_customer_id AS source_customer_id,
  CASE WHEN x.holding_type = 'INTERNAL' THEN concat(x.source_system, '|INTERNAL')
       WHEN x.source_customer_id IS NULL THEN concat(x.source_system, '|UNRESOLVED')
       ELSE concat(x.source_system, '|', x.source_customer_id) END AS customer_key,
  CASE WHEN x.is_wip_order THEN 'WIP' ELSE x.item_category END AS inventory_category,
  CASE WHEN x.is_wip_order THEN 'WIP_IN_PROCESS'
       WHEN x.lot_expiry_date < x.snapshot_date THEN 'EXPIRED'
       ELSE x.base_status END AS stock_status,
  x.status_code AS source_status_code,
  CAST(x.qty AS DECIMAL(18, 4)) AS qty,
  x.uom AS uom,
  x.unit_cost_local AS unit_cost_local,
  x.currency_code AS currency_code,
  CAST(f.rate AS DECIMAL(18, 8)) AS fx_rate_to_usd,
  CAST(round(CAST(x.qty AS DECIMAL(11, 4)) * CAST(x.unit_cost_local AS DECIMAL(15, 6)) * CAST(f.rate AS DECIMAL(9, 8)), 2)
       AS DECIMAL(18, 2)) AS value_usd,
  x.effective_extract_date AS effective_extract_date,
  x.effective_extract_date < x.snapshot_date AS is_carried_forward
FROM priced x
LEFT JOIN fx f ON f.snapshot_date = x.snapshot_date AND f.currency_code = x.currency_code
WHERE x.qty <> 0
