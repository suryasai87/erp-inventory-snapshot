-- Step 5 "dq" (checks), contract §6: nine checks per snapshot_date × source_system. Reconciliation is computed
-- SOURCE-NATIVELY from bronze (JDE implied decimals, SAP batch rule, Oracle vendor-owned exclusion) — independent of
-- the silver decode — and compared with the fact.
INSERT INTO ${gold}.dq_check_result REPLACE WHERE snapshot_date BETWEEN :start AND :end
WITH
{{include _effective_extract.sql}},
jde_onhand AS (
  SELECT e.snapshot_date, e.source_system,
         sum(CAST(li.LIPQOH AS DECIMAL(18, 0)) / CAST(power(10, e.qty_decimals) AS INT)) AS qty
  FROM ${bronze}.jde_f41021 li
  JOIN eff e ON li._source_system = e.source_system AND li._extract_date = e.effective_extract_date
  WHERE e.platform = 'JDE_E1'
  GROUP BY e.snapshot_date, e.source_system
),
jde_wip AS (
  SELECT e.snapshot_date, e.source_system,
         sum(greatest(CAST(wa.WAUORG - wa.WASOQS - wa.WASOCN AS DECIMAL(18, 0)) / CAST(power(10, e.qty_decimals) AS INT), 0)) AS qty
  FROM ${bronze}.jde_f4801 wa
  JOIN eff e ON wa._source_system = e.source_system AND wa._extract_date = e.effective_extract_date
  WHERE e.platform = 'JDE_E1' AND trim(wa.WASRST) < '90'
  GROUP BY e.snapshot_date, e.source_system
),
ora_onhand AS (
  SELECT e.snapshot_date, e.source_system,
         sum(CASE WHEN coalesce(oq.is_consigned, 2) <> 1 THEN oq.primary_transaction_quantity ELSE 0 END) AS qty,
         sum(CASE WHEN oq.is_consigned = 1 THEN oq.primary_transaction_quantity ELSE 0 END) AS vendor_qty
  FROM ${bronze}.ora_mtl_onhand_quantities_detail oq
  JOIN eff e ON oq._source_system = e.source_system AND oq._extract_date = e.effective_extract_date
  WHERE e.platform = 'ORACLE_EBS'
  GROUP BY e.snapshot_date, e.source_system
),
ora_wip AS (
  SELECT e.snapshot_date, e.source_system,
         sum(greatest(wj.start_quantity - wj.quantity_completed - wj.quantity_scrapped, 0)) AS qty
  FROM ${bronze}.ora_wip_discrete_jobs wj
  JOIN eff e ON wj._source_system = e.source_system AND wj._extract_date = e.effective_extract_date
  WHERE e.platform = 'ORACLE_EBS' AND wj.status_type IN (3, 6)
  GROUP BY e.snapshot_date, e.source_system
),
sap_batch AS (
  SELECT e.snapshot_date, e.source_system, mc.MATNR AS matnr, mc.WERKS AS werks,
         coalesce(trim(mc.XCHPF), '') = 'X' AS batch_managed
  FROM ${bronze}.sap_marc mc
  JOIN eff e ON mc._source_system = e.source_system AND mc._extract_date = e.effective_extract_date
  WHERE e.platform = 'SAP_S4'
),
sap_onhand AS (
  SELECT e.snapshot_date, e.source_system,
         sum(md.LABST + md.INSME + md.SPEME + md.UMLME + md.EINME + md.RETME) AS qty
  FROM ${bronze}.sap_mard md
  JOIN eff e ON md._source_system = e.source_system AND md._extract_date = e.effective_extract_date
  JOIN sap_batch b ON b.snapshot_date = e.snapshot_date AND b.source_system = e.source_system
                  AND b.matnr = md.MATNR AND b.werks = md.WERKS AND NOT b.batch_managed
  WHERE e.platform = 'SAP_S4'
  GROUP BY e.snapshot_date, e.source_system
  UNION ALL
  SELECT e.snapshot_date, e.source_system,
         sum(mb.CLABS + mb.CINSM + mb.CSPEM + mb.CUMLM + mb.CEINM + mb.CRETM) AS qty
  FROM ${bronze}.sap_mchb mb
  JOIN eff e ON mb._source_system = e.source_system AND mb._extract_date = e.effective_extract_date
  JOIN sap_batch b ON b.snapshot_date = e.snapshot_date AND b.source_system = e.source_system
                  AND b.matnr = mb.MATNR AND b.werks = mb.WERKS AND b.batch_managed
  WHERE e.platform = 'SAP_S4'
  GROUP BY e.snapshot_date, e.source_system
  UNION ALL
  SELECT e.snapshot_date, e.source_system, sum(mk.KULAB + mk.KUINS + mk.KUEIN) AS qty
  FROM ${bronze}.sap_msku mk
  JOIN eff e ON mk._source_system = e.source_system AND mk._extract_date = e.effective_extract_date
  WHERE e.platform = 'SAP_S4' AND trim(mk.SOBKZ) = 'W'
  GROUP BY e.snapshot_date, e.source_system
),
sap_wip AS (
  SELECT e.snapshot_date, e.source_system, sum(greatest(po.PSMNG - po.WEMNG - po.PSAMG, 0)) AS qty
  FROM ${bronze}.sap_afpo po
  JOIN eff e ON po._source_system = e.source_system AND po._extract_date = e.effective_extract_date
  JOIN ${bronze}.sap_aufk ak
    ON ak._source_system = po._source_system AND ak._extract_date = po._extract_date AND ak.AUFNR = po.AUFNR
  WHERE e.platform = 'SAP_S4' AND trim(ak.AUTYP) = '10' AND trim(ak.PHAS1) = 'X'
    AND coalesce(trim(ak.PHAS2), '') = '' AND coalesce(trim(ak.PHAS3), '') = '' AND coalesce(trim(ak.LOEKZ), '') = ''
  GROUP BY e.snapshot_date, e.source_system
),
bronze_onhand AS (
  SELECT u.snapshot_date, u.source_system, sum(u.qty) AS qty
  FROM (SELECT snapshot_date, source_system, qty FROM jde_onhand
        UNION ALL SELECT snapshot_date, source_system, qty FROM ora_onhand
        UNION ALL SELECT snapshot_date, source_system, qty FROM sap_onhand) u
  GROUP BY u.snapshot_date, u.source_system
),
bronze_wip AS (
  SELECT u.snapshot_date, u.source_system, sum(u.qty) AS qty
  FROM (SELECT snapshot_date, source_system, qty FROM jde_wip
        UNION ALL SELECT snapshot_date, source_system, qty FROM ora_wip
        UNION ALL SELECT snapshot_date, source_system, qty FROM sap_wip) u
  GROUP BY u.snapshot_date, u.source_system
),
silver_m AS (
  SELECT s.snapshot_date, s.source_system,
         count_if(s.inventory_category IS NULL) AS unmapped_n,
         count_if(s.customer_key = concat(s.source_system, '|UNRESOLVED')) AS unresolved_n,
         sum(CASE WHEN s.customer_key = concat(s.source_system, '|UNRESOLVED') THEN s.qty ELSE 0 END) AS unresolved_qty,
         count_if(s.qty < 0) AS negative_n,
         sum(CASE WHEN s.qty < 0 THEN s.qty ELSE 0 END) AS negative_qty
  FROM ${silver}.inv_position_daily s
  WHERE s.snapshot_date BETWEEN :start AND :end
  GROUP BY s.snapshot_date, s.source_system
),
fact_m AS (
  SELECT f.snapshot_date, f.source_system,
         sum(f.on_hand_qty - f.wip_in_process_qty) AS stock_qty,
         sum(f.wip_in_process_qty) AS wip_qty,
         count_if(f.available_qty + f.non_nettable_location_qty + f.quality_inspection_qty + f.hold_qty
                  + f.blocked_qty + f.expired_qty + f.restricted_qty + f.returns_qty + f.in_transit_qty
                  + f.wip_in_process_qty <> f.on_hand_qty) AS status_sum_bad
  FROM ${gold}.fact_inventory_snapshot_daily f
  WHERE f.snapshot_date BETWEEN :start AND :end
  GROUP BY f.snapshot_date, f.source_system
),
dup AS (
  SELECT k.snapshot_date, k.source_system, count(*) AS dup_keys
  FROM (SELECT f.snapshot_date, f.source_system, f.customer_key, f.item_key, f.inventory_category
        FROM ${gold}.fact_inventory_snapshot_daily f
        WHERE f.snapshot_date BETWEEN :start AND :end
        GROUP BY f.snapshot_date, f.source_system, f.customer_key, f.item_key, f.inventory_category
        HAVING count(*) > 1) k
  GROUP BY k.snapshot_date, k.source_system
),
base AS (
  SELECT
    ea.snapshot_date, ea.source_system, ea.effective_extract_date,
    coalesce(bo.qty, 0) AS bronze_qty, coalesce(bw.qty, 0) AS bronze_wip,
    coalesce(fm.stock_qty, 0) AS fact_stock_qty, coalesce(fm.wip_qty, 0) AS fact_wip_qty,
    coalesce(fm.status_sum_bad, 0) AS status_sum_bad, coalesce(d.dup_keys, 0) AS dup_keys,
    coalesce(sm.unmapped_n, 0) AS unmapped_n, coalesce(sm.unresolved_n, 0) AS unresolved_n,
    coalesce(sm.unresolved_qty, 0) AS unresolved_qty, coalesce(sm.negative_n, 0) AS negative_n,
    coalesce(sm.negative_qty, 0) AS negative_qty, coalesce(oo.vendor_qty, 0) AS vendor_qty
  FROM eff_all ea
  LEFT JOIN bronze_onhand bo ON bo.snapshot_date = ea.snapshot_date AND bo.source_system = ea.source_system
  LEFT JOIN bronze_wip bw ON bw.snapshot_date = ea.snapshot_date AND bw.source_system = ea.source_system
  LEFT JOIN fact_m fm ON fm.snapshot_date = ea.snapshot_date AND fm.source_system = ea.source_system
  LEFT JOIN dup d ON d.snapshot_date = ea.snapshot_date AND d.source_system = ea.source_system
  LEFT JOIN silver_m sm ON sm.snapshot_date = ea.snapshot_date AND sm.source_system = ea.source_system
  LEFT JOIN ora_onhand oo ON oo.snapshot_date = ea.snapshot_date AND oo.source_system = ea.source_system
),
checks AS (
  SELECT b.snapshot_date, b.source_system, 'extract_completeness' AS check_name, 'FAIL' AS severity,
         CASE WHEN b.effective_extract_date IS NULL THEN 'FAIL'
              WHEN b.effective_extract_date < b.snapshot_date THEN 'WARN' ELSE 'PASS' END AS status,
         CAST(datediff(b.snapshot_date, b.effective_extract_date) AS DECIMAL(18, 4)) AS observed_value,
         CAST(0 AS DECIMAL(18, 4)) AS expected_value,
         CASE WHEN b.effective_extract_date IS NULL THEN 'MISSING: no complete extract within max_carry_forward_days'
              WHEN b.effective_extract_date < b.snapshot_date
                THEN concat('CARRIED_FORWARD from ', CAST(b.effective_extract_date AS STRING))
              ELSE 'OK: extract of the snapshot date' END AS detail
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'bronze_fact_reconciliation', 'FAIL',
         CASE WHEN b.bronze_qty = b.fact_stock_qty THEN 'PASS' ELSE 'FAIL' END,
         CAST(b.fact_stock_qty AS DECIMAL(18, 4)), CAST(b.bronze_qty AS DECIMAL(18, 4)),
         concat('source-native on-hand ', CAST(CAST(b.bronze_qty AS DECIMAL(18, 4)) AS STRING), ' - fact stock on-hand ',
                CAST(CAST(b.fact_stock_qty AS DECIMAL(18, 4)) AS STRING), ' = ',
                CAST(CAST(b.bronze_qty - b.fact_stock_qty AS DECIMAL(18, 4)) AS STRING))
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'wip_reconciliation', 'FAIL',
         CASE WHEN b.bronze_wip = b.fact_wip_qty THEN 'PASS' ELSE 'FAIL' END,
         CAST(b.fact_wip_qty AS DECIMAL(18, 4)), CAST(b.bronze_wip AS DECIMAL(18, 4)),
         concat('open-order in-process ', CAST(CAST(b.bronze_wip AS DECIMAL(18, 4)) AS STRING), ' - fact wip_in_process ',
                CAST(CAST(b.fact_wip_qty AS DECIMAL(18, 4)) AS STRING), ' = ',
                CAST(CAST(b.bronze_wip - b.fact_wip_qty AS DECIMAL(18, 4)) AS STRING))
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'unmapped_category', 'FAIL',
         CASE WHEN b.unmapped_n = 0 THEN 'PASS' ELSE 'FAIL' END,
         CAST(b.unmapped_n AS DECIMAL(18, 4)), CAST(0 AS DECIMAL(18, 4)),
         concat(CAST(b.unmapped_n AS STRING), ' positions without a governed category mapping')
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'unresolved_customer', 'WARN',
         CASE WHEN b.unresolved_n = 0 THEN 'PASS' ELSE 'WARN' END,
         CAST(b.unresolved_n AS DECIMAL(18, 4)), CAST(0 AS DECIMAL(18, 4)),
         concat(CAST(b.unresolved_n AS STRING), ' consignment positions, qty ',
                CAST(CAST(b.unresolved_qty AS DECIMAL(18, 4)) AS STRING), ' on ', b.source_system, '|UNRESOLVED')
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'negative_on_hand', 'WARN',
         CASE WHEN b.negative_n = 0 THEN 'PASS' ELSE 'WARN' END,
         CAST(b.negative_n AS DECIMAL(18, 4)), CAST(0 AS DECIMAL(18, 4)),
         concat(CAST(b.negative_n AS STRING), ' positions below zero, qty ',
                CAST(CAST(b.negative_qty AS DECIMAL(18, 4)) AS STRING))
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'vendor_owned_excluded', 'INFO', 'PASS',
         CAST(b.vendor_qty AS DECIMAL(18, 4)), CAST(NULL AS DECIMAL(18, 4)),
         concat('vendor-owned consigned qty excluded from on-hand: ', CAST(CAST(b.vendor_qty AS DECIMAL(18, 4)) AS STRING))
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'duplicate_grain', 'FAIL',
         CASE WHEN b.dup_keys = 0 THEN 'PASS' ELSE 'FAIL' END,
         CAST(b.dup_keys AS DECIMAL(18, 4)), CAST(0 AS DECIMAL(18, 4)),
         concat(CAST(b.dup_keys AS STRING), ' duplicate fact keys')
  FROM base b
  UNION ALL
  SELECT b.snapshot_date, b.source_system, 'status_sum', 'FAIL',
         CASE WHEN b.status_sum_bad = 0 THEN 'PASS' ELSE 'FAIL' END,
         CAST(b.status_sum_bad AS DECIMAL(18, 4)), CAST(0 AS DECIMAL(18, 4)),
         concat(CAST(b.status_sum_bad AS STRING), ' fact rows where the status columns do not sum to on_hand_qty')
  FROM base b
)
SELECT
  c.snapshot_date AS snapshot_date,
  c.source_system AS source_system,
  c.check_name AS check_name,
  c.severity AS severity,
  c.status AS status,
  c.observed_value AS observed_value,
  c.expected_value AS expected_value,
  c.detail AS detail,
  :run_id AS run_id
FROM checks c
