-- Oracle EBS R12 (ORA_INTL, ORA_AMER) → atomic positions. Contract §4 "Oracle EBS".
--   on hand MTL_ONHAND_QUANTITIES_DETAIL summed per item × org × subinventory × lot (one detail row per receipt);
--   vendor-owned rows (is_consigned = 1) excluded; lot material status overrides the subinventory status;
--   subinventory availability_type 2 → NON_NETTABLE_LOCATION when no higher-precedence status applies;
--   consignment subinventories (attribute2 'CONSIGNMENT') resolve attribute1 → HZ_CUST_ACCOUNTS → HZ_PARTIES;
--   cost CST_ITEM_COSTS cost_type_id 1 (Frozen); currency via set_of_books_id → GL_LEDGERS;
--   open discrete jobs (status_type 3 Released, 6 On Hold) add WIP_IN_PROCESS positions.
WITH
{{include _effective_extract.sql}},
e AS (
  SELECT * FROM eff WHERE platform = 'ORACLE_EBS'
),
orgs AS (
  SELECT e.snapshot_date, od._source_system AS source_system, od.organization_id AS org_id,
         od.organization_code AS org_code, od.set_of_books_id AS ledger_id
  FROM ${bronze}.ora_org_organization_definitions od
  JOIN e ON od._source_system = e.source_system AND od._extract_date = e.effective_extract_date
),
ledgers AS (
  SELECT e.snapshot_date, gl._source_system AS source_system, gl.ledger_id, gl.currency_code
  FROM ${bronze}.ora_gl_ledgers gl
  JOIN e ON gl._source_system = e.source_system AND gl._extract_date = e.effective_extract_date
),
subinv AS (
  SELECT e.snapshot_date, si._source_system AS source_system, si.organization_id AS org_id,
         si.secondary_inventory_name AS subinv, si.availability_type, si.status_id,
         nullif(trim(si.attribute1), '') AS attribute1, trim(si.attribute2) AS attribute2
  FROM ${bronze}.ora_mtl_secondary_inventories si
  JOIN e ON si._source_system = e.source_system AND si._extract_date = e.effective_extract_date
),
statuses AS (
  SELECT e.snapshot_date, ms._source_system AS source_system, ms.status_id, ms.status_code
  FROM ${bronze}.ora_mtl_material_statuses_b ms
  JOIN e ON ms._source_system = e.source_system AND ms._extract_date = e.effective_extract_date
),
lots AS (
  SELECT e.snapshot_date, ln._source_system AS source_system, ln.inventory_item_id AS item_id,
         ln.organization_id AS org_id, ln.lot_number, CAST(ln.expiration_date AS DATE) AS lot_expiry_date,
         ln.status_id
  FROM ${bronze}.ora_mtl_lot_numbers ln
  JOIN e ON ln._source_system = e.source_system AND ln._extract_date = e.effective_extract_date
),
items AS (
  SELECT e.snapshot_date, sib._source_system AS source_system, sib.inventory_item_id AS item_id,
         sib.organization_id AS org_id, trim(sib.item_type) AS item_type, trim(sib.primary_uom_code) AS uom
  FROM ${bronze}.ora_mtl_system_items_b sib
  JOIN e ON sib._source_system = e.source_system AND sib._extract_date = e.effective_extract_date
),
costs AS (
  SELECT e.snapshot_date, ic._source_system AS source_system, ic.inventory_item_id AS item_id,
         ic.organization_id AS org_id, ic.item_cost
  FROM ${bronze}.ora_cst_item_costs ic
  JOIN e ON ic._source_system = e.source_system AND ic._extract_date = e.effective_extract_date
  WHERE ic.cost_type_id = 1
),
accounts AS (
  SELECT e.snapshot_date, ca._source_system AS source_system, trim(ca.account_number) AS account_number,
         ca.party_id
  FROM ${bronze}.ora_hz_cust_accounts ca
  JOIN e ON ca._source_system = e.source_system AND ca._extract_date = e.effective_extract_date
),
parties AS (
  SELECT e.snapshot_date, hp._source_system AS source_system, hp.party_id
  FROM ${bronze}.ora_hz_parties hp
  JOIN e ON hp._source_system = e.source_system AND hp._extract_date = e.effective_extract_date
),
onhand AS (
  SELECT e.snapshot_date, e.effective_extract_date, oq._source_system AS source_system,
         oq.inventory_item_id AS item_id, oq.organization_id AS org_id, oq.subinventory_code AS subinv,
         coalesce(oq.lot_number, '') AS lot_number, sum(oq.primary_transaction_quantity) AS qty,
         false AS is_wip_order
  FROM ${bronze}.ora_mtl_onhand_quantities_detail oq
  JOIN e ON oq._source_system = e.source_system AND oq._extract_date = e.effective_extract_date
  WHERE coalesce(oq.is_consigned, 2) <> 1
  GROUP BY e.snapshot_date, e.effective_extract_date, oq._source_system, oq.inventory_item_id, oq.organization_id,
           oq.subinventory_code, coalesce(oq.lot_number, '')
),
jobs AS (
  SELECT e.snapshot_date, e.effective_extract_date, wj._source_system AS source_system,
         wj.primary_item_id AS item_id, wj.organization_id AS org_id,
         concat('WO:', CAST(wj.wip_entity_id AS STRING)) AS subinv, '' AS lot_number,
         greatest(wj.start_quantity - wj.quantity_completed - wj.quantity_scrapped, 0) AS qty,
         true AS is_wip_order
  FROM ${bronze}.ora_wip_discrete_jobs wj
  JOIN e ON wj._source_system = e.source_system AND wj._extract_date = e.effective_extract_date
  WHERE wj.status_type IN (3, 6)
),
pos AS (
  SELECT * FROM onhand
  UNION ALL
  SELECT * FROM jobs
),
resolved AS (
  SELECT
    p.*,
    o.org_code,
    l.currency_code,
    it.uom,
    cm.inventory_category AS item_category,
    CAST(ct.item_cost AS DECIMAL(18, 6)) AS unit_cost_local,
    lt.lot_expiry_date,
    s.availability_type,
    CASE WHEN s.attribute2 = 'CONSIGNMENT' THEN 'CUSTOMER_CONSIGNMENT' ELSE 'INTERNAL' END AS holding_type,
    CASE WHEN s.attribute2 = 'CONSIGNMENT' AND pa.party_id IS NOT NULL THEN ac.account_number END AS source_customer_id,
    st.status_code,
    sm.stock_status AS base_status,
    lm.stock_status AS location_status
  FROM pos p
  LEFT JOIN orgs o ON o.snapshot_date = p.snapshot_date AND o.source_system = p.source_system AND o.org_id = p.org_id
  LEFT JOIN ledgers l ON l.snapshot_date = p.snapshot_date AND l.source_system = p.source_system
                     AND l.ledger_id = o.ledger_id
  LEFT JOIN items it ON it.snapshot_date = p.snapshot_date AND it.source_system = p.source_system
                    AND it.item_id = p.item_id AND it.org_id = p.org_id
  LEFT JOIN ${gold}.ref_item_category_map cm
    ON cm.source_system = p.source_system AND cm.source_attribute = 'item_type' AND cm.source_value = it.item_type
  LEFT JOIN costs ct ON ct.snapshot_date = p.snapshot_date AND ct.source_system = p.source_system
                    AND ct.item_id = p.item_id AND ct.org_id = p.org_id
  LEFT JOIN subinv s ON s.snapshot_date = p.snapshot_date AND s.source_system = p.source_system
                    AND s.org_id = p.org_id AND s.subinv = p.subinv
  LEFT JOIN lots lt ON lt.snapshot_date = p.snapshot_date AND lt.source_system = p.source_system
                   AND lt.item_id = p.item_id AND lt.org_id = p.org_id AND lt.lot_number = p.lot_number
                   AND p.lot_number <> ''
  LEFT JOIN statuses st ON st.snapshot_date = p.snapshot_date AND st.source_system = p.source_system
                       AND st.status_id = coalesce(lt.status_id, s.status_id)
  LEFT JOIN ${gold}.ref_source_status_map sm
    ON sm.source_system = p.source_system AND sm.code_type = 'ORA_MATERIAL_STATUS' AND sm.source_code = st.status_code
  LEFT JOIN ${gold}.ref_source_status_map lm
    ON lm.source_system = p.source_system AND lm.code_type = 'ORA_SUBINV_AVAILABILITY'
   AND lm.source_code = CAST(s.availability_type AS STRING)
  LEFT JOIN accounts ac ON ac.snapshot_date = p.snapshot_date AND ac.source_system = p.source_system
                       AND ac.account_number = s.attribute1
  LEFT JOIN parties pa ON pa.snapshot_date = p.snapshot_date AND pa.source_system = p.source_system
                      AND pa.party_id = ac.party_id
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
  sha2(concat_ws('|', x.source_system, x.org_code, x.subinv, CAST(x.item_id AS STRING), x.lot_number,
                 coalesce(x.status_code, ''), coalesce(x.source_customer_id, '')), 256) AS position_id,
  x.source_system AS source_system,
  'ORACLE_EBS' AS platform,
  x.org_code AS org_code,
  x.subinv AS location_code,
  CAST(x.item_id AS STRING) AS source_item_id,
  concat(x.source_system, '|', CAST(x.item_id AS STRING)) AS item_key,
  x.lot_number AS lot_number,
  x.lot_expiry_date AS lot_expiry_date,
  x.holding_type AS holding_type,
  x.source_customer_id AS source_customer_id,
  CASE WHEN x.holding_type = 'INTERNAL' THEN concat(x.source_system, '|INTERNAL')
       WHEN x.source_customer_id IS NULL THEN concat(x.source_system, '|UNRESOLVED')
       ELSE concat(x.source_system, '|', x.source_customer_id) END AS customer_key,
  CASE WHEN x.is_wip_order THEN 'WIP' ELSE x.item_category END AS inventory_category,
  x.stock_status AS stock_status,
  CASE WHEN x.is_wip_order THEN 'status_type 3/6'
       WHEN x.stock_status = 'NON_NETTABLE_LOCATION' THEN concat('availability_type ', CAST(x.availability_type AS STRING))
       ELSE x.status_code END AS source_status_code,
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
WHERE x.qty <> 0
