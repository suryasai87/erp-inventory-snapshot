-- Step 5 "dq" (audit): one row per snapshot_date × source_system — effective extract, OK / CARRIED_FORWARD / MISSING,
-- bronze / silver / fact row counts and the day's totals.
INSERT INTO ${gold}.snapshot_load_audit REPLACE WHERE snapshot_date BETWEEN :start AND :end
WITH
{{include _effective_extract.sql}},
versions AS (
  SELECT DISTINCT r.rule_version, r.effective_from FROM ${gold}.ref_nettable_rule r
),
rule_in_force AS (
  SELECT d.snapshot_date, max(v.rule_version) AS rule_version
  FROM dates d
  JOIN versions v ON v.effective_from <= d.snapshot_date
  GROUP BY d.snapshot_date
),
positions AS (
  SELECT s.snapshot_date, s.source_system, count(*) AS position_rows
  FROM ${silver}.inv_position_daily s
  WHERE s.snapshot_date BETWEEN :start AND :end
  GROUP BY s.snapshot_date, s.source_system
),
facts AS (
  SELECT f.snapshot_date, f.source_system, count(*) AS fact_rows, sum(f.on_hand_qty) AS on_hand_qty,
         sum(f.nettable_qty) AS nettable_qty, sum(f.on_hand_value_usd) AS on_hand_value_usd
  FROM ${gold}.fact_inventory_snapshot_daily f
  WHERE f.snapshot_date BETWEEN :start AND :end
  GROUP BY f.snapshot_date, f.source_system
)
SELECT
  ea.snapshot_date AS snapshot_date,
  ea.source_system AS source_system,
  ea.effective_extract_date AS effective_extract_date,
  CASE WHEN ea.effective_extract_date IS NULL THEN 'MISSING'
       WHEN ea.effective_extract_date < ea.snapshot_date THEN 'CARRIED_FORWARD'
       ELSE 'OK' END AS status,
  CAST(coalesce(ce.bronze_rows, 0) AS BIGINT) AS bronze_rows,
  CAST(coalesce(p.position_rows, 0) AS BIGINT) AS position_rows,
  CAST(coalesce(f.fact_rows, 0) AS BIGINT) AS fact_rows,
  CAST(coalesce(f.on_hand_qty, 0) AS DECIMAL(18, 4)) AS on_hand_qty,
  CAST(coalesce(f.nettable_qty, 0) AS DECIMAL(18, 4)) AS nettable_qty,
  CAST(coalesce(f.on_hand_value_usd, 0) AS DECIMAL(18, 2)) AS on_hand_value_usd,
  rv.rule_version AS rule_version,
  :run_id AS run_id,
  current_timestamp() AS loaded_at
FROM eff_all ea
LEFT JOIN complete_extracts ce
  ON ce.source_system = ea.source_system AND ce.extract_date = ea.effective_extract_date
LEFT JOIN positions p ON p.snapshot_date = ea.snapshot_date AND p.source_system = ea.source_system
LEFT JOIN facts f ON f.snapshot_date = ea.snapshot_date AND f.source_system = ea.source_system
LEFT JOIN rule_in_force rv ON rv.snapshot_date = ea.snapshot_date
