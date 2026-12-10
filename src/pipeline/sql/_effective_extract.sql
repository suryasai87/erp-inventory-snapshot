-- Shared CTEs (included by every statement that needs them). Contract §5 step 3: per source and snapshot date the
-- effective extract is the latest COMPLETE extract (every bronze table of the platform family in the manifest)
-- with extract_date <= snapshot_date and within ref_source_system.max_carry_forward_days. None ⇒ MISSING.
dates AS (
  SELECT explode(sequence(:start, :end)) AS snapshot_date
),
complete_extracts AS (
  SELECT
    m.source_system,
    m.extract_date,
    sum(m.row_count) AS bronze_rows
  FROM ${bronze}.extract_manifest m
  JOIN ${gold}.ref_source_system rs ON rs.source_system = m.source_system
  WHERE m.extract_date BETWEEN date_sub(:start, 31) AND :end
  GROUP BY m.source_system, m.extract_date, rs.platform
  HAVING count(DISTINCT m.table_name) = CASE rs.platform
    WHEN 'JDE_E1' THEN ${n_tables_JDE_E1}
    WHEN 'ORACLE_EBS' THEN ${n_tables_ORACLE_EBS}
    WHEN 'SAP_S4' THEN ${n_tables_SAP_S4} END
),
eff_all AS (
  SELECT
    d.snapshot_date,
    rs.source_system,
    rs.platform,
    rs.qty_decimals,
    rs.cost_decimals,
    max(ce.extract_date) AS effective_extract_date
  FROM dates d
  CROSS JOIN ${gold}.ref_source_system rs
  LEFT JOIN complete_extracts ce
    ON ce.source_system = rs.source_system
   AND ce.extract_date <= d.snapshot_date
   AND ce.extract_date >= date_sub(d.snapshot_date, rs.max_carry_forward_days)
  GROUP BY d.snapshot_date, rs.source_system, rs.platform, rs.qty_decimals, rs.cost_decimals
),
eff AS (
  SELECT * FROM eff_all WHERE effective_extract_date IS NOT NULL
),
fx AS (
  -- USD rate of the snapshot date (as-of: latest rate within the 7 days before, for feed gaps)
  SELECT d.snapshot_date, r.from_currency AS currency_code, max_by(r.rate, r.rate_date) AS rate
  FROM dates d
  JOIN ${gold}.ref_fx_rate_daily r
    ON r.rate_date <= d.snapshot_date AND r.rate_date >= date_sub(d.snapshot_date, 7) AND r.to_currency = 'USD'
  GROUP BY d.snapshot_date, r.from_currency
),
precedence AS (
  SELECT stock_status, precedence FROM ${gold}.dim_stock_status
)
