-- Step 3 "conform": bronze → erp_inv_silver.inv_position_daily for every snapshot date in [:start, :end].
-- One query per platform family (JDE, Oracle, SAP), then UNION ALL. REPLACE WHERE makes any window rebuild idempotent.
INSERT INTO ${silver}.inv_position_daily REPLACE WHERE snapshot_date BETWEEN :start AND :end
SELECT * FROM (
{{include silver_position_jde.sql}}
)
UNION ALL
SELECT * FROM (
{{include silver_position_oracle.sql}}
)
UNION ALL
SELECT * FROM (
{{include silver_position_sap.sql}}
)
