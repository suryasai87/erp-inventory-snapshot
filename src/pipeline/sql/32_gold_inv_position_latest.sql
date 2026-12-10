-- erp_inv_gold.inv_position_latest: the latest snapshot date's atomic positions (lot drill-down and the app's exact
-- rule-impact preview). Rebuilt on every run from silver.
INSERT OVERWRITE ${gold}.inv_position_latest
SELECT
  s.snapshot_date AS snapshot_date,
  s.position_id AS position_id,
  s.source_system AS source_system,
  s.platform AS platform,
  s.org_code AS org_code,
  s.location_code AS location_code,
  s.source_item_id AS source_item_id,
  s.item_key AS item_key,
  s.lot_number AS lot_number,
  s.lot_expiry_date AS lot_expiry_date,
  s.holding_type AS holding_type,
  s.source_customer_id AS source_customer_id,
  s.customer_key AS customer_key,
  s.inventory_category AS inventory_category,
  s.stock_status AS stock_status,
  s.source_status_code AS source_status_code,
  s.qty AS qty,
  s.uom AS uom,
  s.unit_cost_local AS unit_cost_local,
  s.currency_code AS currency_code,
  s.fx_rate_to_usd AS fx_rate_to_usd,
  s.value_usd AS value_usd,
  s.effective_extract_date AS effective_extract_date,
  s.is_carried_forward AS is_carried_forward
FROM ${silver}.inv_position_daily s
WHERE s.snapshot_date = (SELECT max(snapshot_date) FROM ${silver}.inv_position_daily)
