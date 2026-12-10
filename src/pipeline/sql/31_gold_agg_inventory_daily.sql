-- erp_inv_gold.agg_inventory_daily: daily rollup of the fact (trends / KPIs) per source × category × holding type.
INSERT INTO ${gold}.agg_inventory_daily REPLACE WHERE snapshot_date BETWEEN :start AND :end
SELECT
  f.snapshot_date AS snapshot_date,
  f.source_system AS source_system,
  f.inventory_category AS inventory_category,
  f.holding_type AS holding_type,
  count(*) AS row_count,
  count(DISTINCT f.customer_key) AS customer_count,
  count(DISTINCT f.item_key) AS item_count,
  CAST(sum(f.on_hand_qty) AS DECIMAL(18, 4)) AS on_hand_qty,
  CAST(sum(f.nettable_qty) AS DECIMAL(18, 4)) AS nettable_qty,
  CAST(sum(f.non_nettable_qty) AS DECIMAL(18, 4)) AS non_nettable_qty,
  CAST(sum(f.available_qty) AS DECIMAL(18, 4)) AS available_qty,
  CAST(sum(f.non_nettable_location_qty) AS DECIMAL(18, 4)) AS non_nettable_location_qty,
  CAST(sum(f.quality_inspection_qty) AS DECIMAL(18, 4)) AS quality_inspection_qty,
  CAST(sum(f.hold_qty) AS DECIMAL(18, 4)) AS hold_qty,
  CAST(sum(f.blocked_qty) AS DECIMAL(18, 4)) AS blocked_qty,
  CAST(sum(f.expired_qty) AS DECIMAL(18, 4)) AS expired_qty,
  CAST(sum(f.restricted_qty) AS DECIMAL(18, 4)) AS restricted_qty,
  CAST(sum(f.returns_qty) AS DECIMAL(18, 4)) AS returns_qty,
  CAST(sum(f.in_transit_qty) AS DECIMAL(18, 4)) AS in_transit_qty,
  CAST(sum(f.wip_in_process_qty) AS DECIMAL(18, 4)) AS wip_in_process_qty,
  CAST(sum(f.expiring_30d_qty) AS DECIMAL(18, 4)) AS expiring_30d_qty,
  CAST(sum(f.on_hand_value_usd) AS DECIMAL(18, 2)) AS on_hand_value_usd,
  CAST(sum(f.nettable_value_usd) AS DECIMAL(18, 2)) AS nettable_value_usd,
  CAST(sum(f.non_nettable_value_usd) AS DECIMAL(18, 2)) AS non_nettable_value_usd,
  bool_or(f.is_carried_forward) AS is_carried_forward
FROM ${gold}.fact_inventory_snapshot_daily f
WHERE f.snapshot_date BETWEEN :start AND :end
GROUP BY f.snapshot_date, f.source_system, f.inventory_category, f.holding_type
