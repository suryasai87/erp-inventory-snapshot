-- Step 4 "snapshot": silver → erp_inv_gold.fact_inventory_snapshot_daily at the grain
-- snapshot_date × source_system × customer_key × item_key × inventory_category, with the governed nettable rule
-- version in force (highest ref_nettable_rule.rule_version with effective_from <= snapshot_date). Rows record the
-- version they were computed with, so later rule changes never restate history. REPLACE WHERE ⇒ idempotent.
INSERT INTO ${gold}.fact_inventory_snapshot_daily REPLACE WHERE snapshot_date BETWEEN :start AND :end
WITH
dates AS (
  SELECT explode(sequence(:start, :end)) AS snapshot_date
),
versions AS (
  SELECT DISTINCT r.rule_version, r.effective_from FROM ${gold}.ref_nettable_rule r
),
rule_in_force AS (
  SELECT d.snapshot_date, max(v.rule_version) AS rule_version
  FROM dates d
  JOIN versions v ON v.effective_from <= d.snapshot_date
  GROUP BY d.snapshot_date
),
p AS (
  SELECT
    s.*,
    rv.rule_version,
    coalesce(r.is_nettable, false) AS is_nettable,
    cx.global_customer_id,
    ix.global_item_id
  FROM ${silver}.inv_position_daily s
  JOIN rule_in_force rv ON rv.snapshot_date = s.snapshot_date
  LEFT JOIN ${gold}.ref_nettable_rule r
    ON r.rule_version = rv.rule_version AND r.source_system = s.source_system
   AND r.holding_type = s.holding_type AND r.stock_status = s.stock_status
  LEFT JOIN ${gold}.ref_customer_xref cx
    ON cx.source_system = s.source_system AND cx.source_customer_id = s.source_customer_id
  LEFT JOIN ${gold}.ref_item_xref ix
    ON ix.source_system = s.source_system AND ix.source_item_id = s.source_item_id
  WHERE s.snapshot_date BETWEEN :start AND :end
    AND s.inventory_category IS NOT NULL
)
SELECT
  p.snapshot_date AS snapshot_date,
  p.source_system AS source_system,
  p.customer_key AS customer_key,
  p.item_key AS item_key,
  p.inventory_category AS inventory_category,
  max(p.holding_type) AS holding_type,
  max(p.global_customer_id) AS global_customer_id,
  max(p.global_item_id) AS global_item_id,
  max(p.uom) AS uom,
  CAST(sum(p.qty) AS DECIMAL(18, 4)) AS on_hand_qty,
  CAST(sum(CASE WHEN p.is_nettable THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS nettable_qty,
  CAST(sum(CASE WHEN p.is_nettable THEN 0 ELSE p.qty END) AS DECIMAL(18, 4)) AS non_nettable_qty,
  CAST(sum(CASE WHEN p.stock_status = 'AVAILABLE' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS available_qty,
  CAST(sum(CASE WHEN p.stock_status = 'NON_NETTABLE_LOCATION' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS non_nettable_location_qty,
  CAST(sum(CASE WHEN p.stock_status = 'QUALITY_INSPECTION' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS quality_inspection_qty,
  CAST(sum(CASE WHEN p.stock_status = 'HOLD' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS hold_qty,
  CAST(sum(CASE WHEN p.stock_status = 'BLOCKED' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS blocked_qty,
  CAST(sum(CASE WHEN p.stock_status = 'EXPIRED' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS expired_qty,
  CAST(sum(CASE WHEN p.stock_status = 'RESTRICTED' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS restricted_qty,
  CAST(sum(CASE WHEN p.stock_status = 'RETURNS' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS returns_qty,
  CAST(sum(CASE WHEN p.stock_status = 'IN_TRANSIT' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS in_transit_qty,
  CAST(sum(CASE WHEN p.stock_status = 'WIP_IN_PROCESS' THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS wip_in_process_qty,
  CAST(sum(CASE WHEN p.is_nettable AND p.lot_expiry_date > p.snapshot_date
                 AND p.lot_expiry_date <= date_add(p.snapshot_date, 30) THEN p.qty ELSE 0 END) AS DECIMAL(18, 4)) AS expiring_30d_qty,
  CAST(sum(p.value_usd) AS DECIMAL(18, 2)) AS on_hand_value_usd,
  CAST(sum(CASE WHEN p.is_nettable THEN p.value_usd ELSE 0 END) AS DECIMAL(18, 2)) AS nettable_value_usd,
  CAST(sum(CASE WHEN p.is_nettable THEN 0 ELSE p.value_usd END) AS DECIMAL(18, 2)) AS non_nettable_value_usd,
  CAST(count(DISTINCT nullif(p.lot_number, '')) AS INT) AS lot_count,
  CAST(count(*) AS INT) AS position_count,
  max(p.rule_version) AS rule_version,
  max(p.effective_extract_date) AS effective_extract_date,
  bool_or(p.is_carried_forward) AS is_carried_forward,
  :run_id AS run_id,
  current_timestamp() AS _loaded_at
FROM p
GROUP BY p.snapshot_date, p.source_system, p.customer_key, p.item_key, p.inventory_category
