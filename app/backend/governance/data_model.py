"""``GET /api/data-model`` — the ER payload for the explorer (Architecture → Domains → Entities → Columns), generated
from the shipped model copies (``app/backend/model/sources.yml``, ``warehouse.yml``) and this deployment's schema
names. Everything here is DECLARED documentation metadata over the real contracts:

* ``domains``       every table in exactly one domain: ERP sources (bronze, one domain per platform family + the
                    cross-ERP landing manifest), Conformed (silver), Snapshot & dimensions (gold), Reference &
                    governance, Data quality, Lakebase app.
* ``tables``        ``{name, layer, schema, full_name, store, primary_key, columns:[{name, type, desc, pk, fk}], desc,
                    serve, domain}``; primary keys from the contract (bronze: the natural keys of design §4).
* ``relationships`` logical FKs (``kind`` ``fk``), silver ← bronze lineage and rollups (``lineage``) and the stock-status
                    pivot of the fact (``pivot``) — validated against the model by tests/backend/test_data_model.py.
* ``architecture``  nodes and edges: 6 ERPs (outside the boundary) → bronze → silver → gold → Lakebase serving → app;
                    app → Lakebase app rules → rules_sync → gold.
"""
from __future__ import annotations

import functools
from typing import Any

from backend.core import catalog
from backend.core.config import get_settings

DOMAINS: list[dict[str, str]] = [
    {"id": "erp_jde", "label": "ERP sources · JD Edwards E1",
     "summary": "Landed JDE E1 extracts (JDE APAC 9.2, JD Edwards Americas 9.0 / JD Edwards EMEA 9.1) stored as the ERP stores them: "
                "right-justified MCU, implied decimals, Julian dates."},
    {"id": "erp_oracle", "label": "ERP sources · Oracle EBS",
     "summary": "Landed Oracle EBS R12 extracts (Oracle International, Oracle Americas): on-hand detail, subinventories, "
                "material statuses, lots, items, costs, customers, discrete jobs."},
    {"id": "erp_sap", "label": "ERP sources · SAP S/4HANA",
     "summary": "Landed SAP S/4HANA tables: MARD/MCHB/MSKU stock (batch double-count trap), materials, valuation, "
                "plants, customers and production orders."},
    {"id": "erp_landing", "label": "ERP sources · landing manifest",
     "summary": "One row per source system × extract date × table landed — absence means a missing extract."},
    {"id": "conformed", "label": "Conformed (silver)",
     "summary": "Atomic conformed snapshot positions (org × location × item × lot × status × customer) and orgs."},
    {"id": "snapshot", "label": "Snapshot & dimensions (gold)",
     "summary": "The daily periodic-snapshot fact at Customer × Item × ERP × category, its daily rollup, the latest "
                "atomic positions and the conformed dimensions."},
    {"id": "reference", "label": "Reference & governance",
     "summary": "Governed reference data: source systems, category and status maps, nettable-rule versions, FX, "
                "cross-ERP item / customer xrefs, and the app settings the setup job records."},
    {"id": "dq", "label": "Data quality",
     "summary": "Per date × source load audit (effective extract, carried forward / missing) and DQ check results."},
    {"id": "lakebase_app", "label": "Lakebase app",
     "summary": "App-native Lakebase tables: authoritative nettable rules, versions, change requests, in-app admins "
                "and the audit trail."},
]

_GOLD_DOMAIN = {
    "fact_inventory_snapshot_daily": "snapshot", "agg_inventory_daily": "snapshot", "inv_position_latest": "snapshot",
    "dim_item": "snapshot", "dim_customer": "snapshot", "dim_erp_source": "snapshot", "dim_stock_status": "snapshot",
    "dim_date": "snapshot", "snapshot_load_audit": "dq", "dq_check_result": "dq", "app_settings": "reference",
}
_FAMILY_DOMAIN = {"JDE_E1": "erp_jde", "ORACLE_EBS": "erp_oracle", "SAP_S4": "erp_sap", "ALL": "erp_landing"}

# Natural keys of the landed tables (contracts/SNAPSHOT_FACT_DESIGN.md §4) — every bronze row is per extract date.
_L = ("_source_system", "_extract_date")
BRONZE_KEYS: dict[str, tuple[str, ...]] = {
    "extract_manifest": ("source_system", "extract_date", "table_name"),
    "jde_f41021": _L + ("LIITM", "LIMCU", "LILOCN", "LILOTN"),
    "jde_f4108": _L + ("IOITM", "IOMCU", "IOLOTN"),
    "jde_f4101": _L + ("IMITM",),
    "jde_f4105": _L + ("COITM", "COMCU", "COLEDG"),
    "jde_f0006": _L + ("MCMCU",),
    "jde_f0010": _L + ("CCCO",),
    "jde_f0101": _L + ("ABAN8",),
    "jde_f0116": _L + ("ALAN8",),
    "jde_f0005_lot_status": _L + ("DRSY", "DRRT", "DRKY"),
    "jde_f4801": _L + ("WADOCO",),
    "ora_mtl_onhand_quantities_detail": _L + ("onhand_quantities_id",),
    "ora_mtl_secondary_inventories": _L + ("secondary_inventory_name", "organization_id"),
    "ora_mtl_material_statuses_b": _L + ("status_id",),
    "ora_mtl_lot_numbers": _L + ("inventory_item_id", "organization_id", "lot_number"),
    "ora_mtl_system_items_b": _L + ("inventory_item_id", "organization_id"),
    "ora_cst_item_costs": _L + ("inventory_item_id", "organization_id", "cost_type_id"),
    "ora_org_organization_definitions": _L + ("organization_id",),
    "ora_gl_ledgers": _L + ("ledger_id",),
    "ora_hz_cust_accounts": _L + ("cust_account_id",),
    "ora_hz_parties": _L + ("party_id",),
    "ora_wip_discrete_jobs": _L + ("wip_entity_id",),
    "sap_mara": _L + ("MATNR",),
    "sap_makt": _L + ("MATNR", "SPRAS"),
    "sap_marc": _L + ("MATNR", "WERKS"),
    "sap_mard": _L + ("MATNR", "WERKS", "LGORT"),
    "sap_mchb": _L + ("MATNR", "WERKS", "LGORT", "CHARG"),
    "sap_mch1": _L + ("MATNR", "CHARG"),
    "sap_msku": _L + ("MATNR", "WERKS", "CHARG", "SOBKZ", "KUNNR"),
    "sap_mbew": _L + ("MATNR", "BWKEY", "BWTAR"),
    "sap_t001w": _L + ("WERKS",),
    "sap_t001k": _L + ("BWKEY",),
    "sap_t001": _L + ("BUKRS",),
    "sap_kna1": _L + ("KUNNR",),
    "sap_aufk": _L + ("AUFNR",),
    "sap_afpo": _L + ("AUFNR", "POSNR"),
}

_STATUS_COLUMNS = ("expired_qty", "blocked_qty", "hold_qty", "quality_inspection_qty", "restricted_qty", "returns_qty",
                   "in_transit_qty", "non_nettable_location_qty", "available_qty", "wip_in_process_qty")


def _r(frm: str, fcols: str | tuple, to: str, tcols: str | tuple, label: str, kind: str = "fk") -> dict[str, Any]:
    fc = (fcols,) if isinstance(fcols, str) else tuple(fcols)
    tc = (tcols,) if isinstance(tcols, str) else tuple(tcols)
    return {"from_table": frm, "from_columns": list(fc), "to_table": to, "to_columns": list(tc), "label": label,
            "kind": kind}


FACT = "fact_inventory_snapshot_daily"
POS = "inv_position_daily"
GRAIN = ("snapshot_date", "source_system", "customer_key", "item_key", "inventory_category")

RELATIONSHIPS: list[dict[str, Any]] = [
    # ---- gold star schema
    _r(FACT, "item_key", "dim_item", "item_key", "item"),
    _r(FACT, "customer_key", "dim_customer", "customer_key", "customer (or <SRC>|INTERNAL / UNRESOLVED)"),
    _r(FACT, "source_system", "dim_erp_source", "source_system", "ERP source"),
    _r(FACT, "snapshot_date", "dim_date", "date", "snapshot date"),
    _r(FACT, _STATUS_COLUMNS, "dim_stock_status", "fact_column", "one <status>_qty column per stock status", "pivot"),
    _r(FACT, ("rule_version", "source_system", "holding_type"), "ref_nettable_rule",
       ("rule_version", "source_system", "holding_type"), "computed with the rule version in force"),
    _r("agg_inventory_daily", ("snapshot_date", "source_system", "inventory_category", "holding_type"), FACT,
       ("snapshot_date", "source_system", "inventory_category", "holding_type"), "daily rollup of", "lineage"),
    _r("agg_inventory_daily", "source_system", "dim_erp_source", "source_system", "ERP source"),
    _r("agg_inventory_daily", "snapshot_date", "dim_date", "date", "snapshot date"),
    _r("inv_position_latest", "item_key", "dim_item", "item_key", "item"),
    _r("inv_position_latest", "customer_key", "dim_customer", "customer_key", "customer"),
    _r("inv_position_latest", "stock_status", "dim_stock_status", "stock_status", "stock status"),
    _r("inv_position_latest", "source_system", "dim_erp_source", "source_system", "ERP source"),
    _r("inv_position_latest", ("snapshot_date", "position_id"), POS, ("snapshot_date", "position_id"),
       "latest date of", "lineage"),
    _r(POS, GRAIN, FACT, GRAIN, "aggregated into the fact grain", "lineage"),
    # ---- data quality
    _r("snapshot_load_audit", "source_system", "dim_erp_source", "source_system", "ERP source"),
    _r("snapshot_load_audit", "snapshot_date", "dim_date", "date", "snapshot date"),
    _r("dq_check_result", ("snapshot_date", "source_system"), "snapshot_load_audit", ("snapshot_date", "source_system"),
       "checks of the load"),
    _r("snapshot_load_audit", ("source_system", "effective_extract_date"), "extract_manifest",
       ("source_system", "extract_date"), "effective extract", "lineage"),
    # ---- reference maps → dimensions
    _r("dim_item", ("source_system", "source_category_attribute", "source_category_value"), "ref_item_category_map",
       ("source_system", "source_attribute", "source_value"), "governed category mapping"),
    _r("dim_item", ("source_system", "source_item_id"), "ref_item_xref", ("source_system", "source_item_id"),
       "global item cross-reference"),
    _r("dim_customer", ("source_system", "source_customer_id"), "ref_customer_xref",
       ("source_system", "source_customer_id"), "global customer cross-reference"),
    _r("dim_erp_source", "source_system", "ref_source_system", "source_system", "source system registry"),
    _r("ref_source_status_map", "stock_status", "dim_stock_status", "stock_status", "maps a source code to"),
    _r("ref_source_status_map", "source_system", "ref_source_system", "source_system", "source system"),
    _r("ref_item_category_map", "source_system", "ref_source_system", "source_system", "source system"),
    _r("ref_nettable_rule", "stock_status", "dim_stock_status", "stock_status", "stock status"),
    _r("ref_nettable_rule", "source_system", "ref_source_system", "source_system", "source system"),
    # ---- silver
    _r(POS, ("source_system", "org_code"), "dim_org", ("source_system", "org_code"), "org"),
    _r(POS, "item_key", "dim_item", "item_key", "item"),
    _r(POS, "customer_key", "dim_customer", "customer_key", "customer"),
    _r(POS, "stock_status", "dim_stock_status", "stock_status", "conformed stock status"),
    _r(POS, ("currency_code", "snapshot_date"), "ref_fx_rate_daily", ("from_currency", "rate_date"),
       "FX at the snapshot date"),
    _r("dim_org", "source_system", "ref_source_system", "source_system", "source system"),
    # ---- silver ← bronze lineage (per platform adapter)
    _r(POS, "source_item_id", "jde_f41021", "LIITM", "JDE on hand (LIPQOH / 10^qty_decimals)", "lineage"),
    _r(POS, "lot_number", "jde_f4108", "IOLOTN", "JDE lot status + Julian expiry", "lineage"),
    _r(POS, "source_item_id", "jde_f4801", "WAITM", "JDE open work orders → WIP", "lineage"),
    _r(POS, "unit_cost_local", "jde_f4105", "COUNCS", "JDE standard cost (/10^4)", "lineage"),
    _r(POS, "currency_code", "jde_f0010", "CCCRCD", "JDE company currency", "lineage"),
    _r(POS, "source_status_code", "jde_f0005_lot_status", "DRKY", "JDE lot status code (UDC 41/L)", "lineage"),
    _r(POS, "source_item_id", "ora_mtl_onhand_quantities_detail", "inventory_item_id", "Oracle on hand", "lineage"),
    _r(POS, "location_code", "ora_mtl_secondary_inventories", "secondary_inventory_name", "Oracle subinventory",
       "lineage"),
    _r(POS, "lot_number", "ora_mtl_lot_numbers", "lot_number", "Oracle lot status + expiry", "lineage"),
    _r(POS, "source_status_code", "ora_mtl_material_statuses_b", "status_code", "Oracle material status", "lineage"),
    _r(POS, "source_item_id", "ora_wip_discrete_jobs", "primary_item_id", "Oracle discrete jobs → WIP", "lineage"),
    _r(POS, "unit_cost_local", "ora_cst_item_costs", "item_cost", "Oracle frozen cost", "lineage"),
    _r(POS, "currency_code", "ora_gl_ledgers", "currency_code", "Oracle ledger currency", "lineage"),
    _r(POS, "source_item_id", "sap_mard", "MATNR", "SAP storage-location stock (non-batch materials)", "lineage"),
    _r(POS, "lot_number", "sap_mchb", "CHARG", "SAP batch stock (batch-managed materials)", "lineage"),
    _r(POS, "source_customer_id", "sap_msku", "KUNNR", "SAP customer consignment (SOBKZ W)", "lineage"),
    _r(POS, "source_item_id", "sap_afpo", "MATNR", "SAP production order items → WIP", "lineage"),
    _r(POS, "unit_cost_local", "sap_mbew", "STPRS", "SAP valuation (price unit PEINH)", "lineage"),
    _r(POS, "currency_code", "sap_t001", "WAERS", "SAP company-code currency", "lineage"),
    _r("dim_item", "source_item_id", "jde_f4101", "IMITM", "JDE item master", "lineage"),
    _r("dim_item", "source_item_id", "ora_mtl_system_items_b", "inventory_item_id", "Oracle item master", "lineage"),
    _r("dim_item", "source_item_id", "sap_mara", "MATNR", "SAP material master (ALPHA stripped)", "lineage"),
    _r("dim_customer", "source_customer_id", "jde_f0101", "ABAN8", "JDE address book", "lineage"),
    _r("dim_customer", "source_customer_id", "ora_hz_cust_accounts", "account_number", "Oracle customer account",
       "lineage"),
    _r("dim_customer", "source_customer_id", "sap_kna1", "KUNNR", "SAP customer master", "lineage"),
    _r("dim_org", "org_code", "jde_f0006", "MCMCU", "JDE business unit (trimmed)", "lineage"),
    _r("dim_org", "org_code", "ora_org_organization_definitions", "organization_code", "Oracle organization", "lineage"),
    _r("dim_org", "org_code", "sap_t001w", "WERKS", "SAP plant", "lineage"),
    # ---- bronze internal joins (per platform)
    _r("jde_f41021", "LIITM", "jde_f4101", "IMITM", "item"),
    _r("jde_f41021", ("LIITM", "LIMCU", "LILOTN"), "jde_f4108", ("IOITM", "IOMCU", "IOLOTN"), "lot master"),
    _r("jde_f41021", "LIMCU", "jde_f0006", "MCMCU", "branch / plant"),
    _r("jde_f4108", "IOLOTS", "jde_f0005_lot_status", "DRKY", "lot status code"),
    _r("jde_f4105", "COITM", "jde_f4101", "IMITM", "item cost"),
    _r("jde_f4801", "WAITM", "jde_f4101", "IMITM", "work-order item"),
    _r("jde_f0006", "MCCO", "jde_f0010", "CCCO", "company"),
    _r("jde_f0006", "MCAN8", "jde_f0101", "ABAN8", "consignment customer"),
    _r("jde_f0116", "ALAN8", "jde_f0101", "ABAN8", "address"),
    _r("ora_mtl_onhand_quantities_detail", ("inventory_item_id", "organization_id"), "ora_mtl_system_items_b",
       ("inventory_item_id", "organization_id"), "item"),
    _r("ora_mtl_onhand_quantities_detail", ("subinventory_code", "organization_id"), "ora_mtl_secondary_inventories",
       ("secondary_inventory_name", "organization_id"), "subinventory"),
    _r("ora_mtl_onhand_quantities_detail", ("inventory_item_id", "organization_id", "lot_number"), "ora_mtl_lot_numbers",
       ("inventory_item_id", "organization_id", "lot_number"), "lot"),
    _r("ora_mtl_secondary_inventories", "status_id", "ora_mtl_material_statuses_b", "status_id", "subinventory status"),
    _r("ora_mtl_lot_numbers", "status_id", "ora_mtl_material_statuses_b", "status_id", "lot status (overrides)"),
    _r("ora_mtl_secondary_inventories", "attribute1", "ora_hz_cust_accounts", "account_number",
       "consignment customer (DFF attribute1)"),
    _r("ora_hz_cust_accounts", "party_id", "ora_hz_parties", "party_id", "party"),
    _r("ora_cst_item_costs", ("inventory_item_id", "organization_id"), "ora_mtl_system_items_b",
       ("inventory_item_id", "organization_id"), "item cost"),
    _r("ora_wip_discrete_jobs", ("primary_item_id", "organization_id"), "ora_mtl_system_items_b",
       ("inventory_item_id", "organization_id"), "assembly item"),
    _r("ora_org_organization_definitions", "set_of_books_id", "ora_gl_ledgers", "ledger_id", "ledger"),
    _r("sap_marc", "MATNR", "sap_mara", "MATNR", "material"),
    _r("sap_makt", "MATNR", "sap_mara", "MATNR", "description"),
    _r("sap_mard", ("MATNR", "WERKS"), "sap_marc", ("MATNR", "WERKS"), "plant material (XCHPF batch flag)"),
    _r("sap_mchb", ("MATNR", "WERKS", "LGORT"), "sap_mard", ("MATNR", "WERKS", "LGORT"),
       "batches of (MARD holds their totals)"),
    _r("sap_mchb", ("MATNR", "CHARG"), "sap_mch1", ("MATNR", "CHARG"), "batch master (expiry)"),
    _r("sap_msku", ("MATNR", "WERKS"), "sap_marc", ("MATNR", "WERKS"), "plant material"),
    _r("sap_msku", "KUNNR", "sap_kna1", "KUNNR", "consignment customer"),
    _r("sap_mbew", "MATNR", "sap_mara", "MATNR", "valuation"),
    _r("sap_mbew", "BWKEY", "sap_t001k", "BWKEY", "valuation area"),
    _r("sap_t001w", "BWKEY", "sap_t001k", "BWKEY", "plant valuation area"),
    _r("sap_t001k", "BUKRS", "sap_t001", "BUKRS", "company code"),
    _r("sap_marc", "WERKS", "sap_t001w", "WERKS", "plant"),
    _r("sap_afpo", "AUFNR", "sap_aufk", "AUFNR", "production order"),
    _r("sap_afpo", "MATNR", "sap_mara", "MATNR", "order material"),
    _r("extract_manifest", "source_system", "ref_source_system", "source_system", "source system"),
    # ---- Lakebase app
    _r("nettable_rule", "rule_version", "rule_version", "rule_version", "last changed in"),
    _r("rule_version", "request_id", "rule_change_request", "request_id", "approved request"),
    _r("rule_change_request", "resulting_rule_version", "rule_version", "rule_version", "produced version"),
    _r("rule_change_request", ("source_system", "holding_type", "stock_status"), "nettable_rule",
       ("source_system", "holding_type", "stock_status"), "proposes a change to"),
    _r("nettable_rule", ("rule_version", "source_system", "holding_type", "stock_status"), "ref_nettable_rule",
       ("rule_version", "source_system", "holding_type", "stock_status"),
       "rules_sync appends every approved version to Unity Catalog", "lineage"),
    _r("nettable_rule", "stock_status", "dim_stock_status", "stock_status", "stock status"),
]


def _schema_for(layer: str) -> str:
    s = get_settings()
    return {"bronze": s.bronze_schema, "silver": s.silver_schema, "gold": s.gold_schema,
            "lakebase": s.app_schema}.get(layer, s.gold_schema)


def _domain_for(name: str, spec: catalog.TableSpec) -> str:
    if spec.layer == "bronze":
        return _FAMILY_DOMAIN.get(spec.family or "ALL", "erp_landing")
    if spec.layer == "lakebase":
        return "lakebase_app"
    if spec.layer == "silver":
        return "conformed"
    if name.startswith("ref_"):
        return "reference"
    return _GOLD_DOMAIN.get(name, "snapshot")


def all_tables() -> dict[str, catalog.TableSpec]:
    """Every table of the model by name (bronze, silver/gold/reference, Lakebase app) — names are unique."""
    out: dict[str, catalog.TableSpec] = {}
    for group in (catalog.bronze_tables(), catalog.tables(), catalog.app_tables()):
        for name, spec in group.items():
            if name in out:
                raise ValueError(f"table name {name!r} appears twice in the model")
            out[name] = spec
    return out


def _pk(name: str, spec: catalog.TableSpec) -> list[str]:
    if spec.layer == "bronze":
        return [c for c in BRONZE_KEYS.get(name, ()) if c in spec.columns]
    return list(spec.pk)


def _architecture() -> dict[str, Any]:
    s = get_settings()
    nodes: list[dict[str, Any]] = []
    for i, (src, meta) in enumerate(catalog.SOURCE_INSTANCES.items()):
        nodes.append({"id": f"erp_{src.lower()}", "label": meta["name"],
                      "sub": f"{catalog.PLATFORM_FAMILIES[meta['platform']]} {meta['release']} · {meta['region']}",
                      "kind": "external", "zone": "outside", "lane": "source", "order": i,
                      "detail": f"source_system {src} — system of record, read via daily extracts (never written)"})
    inside = [
        ("daily_job", "Lakeflow Job · daily", "land → rules_sync → conform → snapshot → DQ → serve", "service", "orchestration"),
        ("uc_bronze", "Bronze", f"{s.catalog}.{s.bronze_schema} · landed as the ERP stores it", "layer", "bronze"),
        ("uc_silver", "Silver", f"{s.catalog}.{s.silver_schema} · conformed atomic positions", "layer", "silver"),
        ("uc_gold", "Gold", f"{s.catalog}.{s.gold_schema} · daily snapshot fact, dimensions, DQ", "layer", "gold"),
        ("metric_view", "Metric view", "mv_inventory_snapshot · semi-additive measures", "service", "gold"),
        ("lakebase_serving", "Lakebase serving", f"{s.serving_schema} · synced tables (read-only)", "store", "lakebase"),
        ("lakebase_app", "Lakebase app", f"{s.app_schema} · governed rules, requests, admins, audit", "store", "lakebase"),
        ("rules_sync", "rules_sync", "daily-job task: approved rule versions → ref_nettable_rule", "service", "orchestration"),
        ("app", "Databricks App", f"{s.app_name} · FastAPI + React", "consumer", "app"),
    ]
    for i, (nid, label, sub, kind, lane) in enumerate(inside):
        nodes.append({"id": nid, "label": label, "sub": sub, "kind": kind, "zone": "inside", "lane": lane, "order": i})
    edges = [{"from": f"erp_{src.lower()}", "to": "uc_bronze", "label": "daily extract"} for src in catalog.SOURCE_SYSTEMS]
    edges += [
        {"from": "daily_job", "to": "uc_bronze", "label": "orchestrates"},
        {"from": "uc_bronze", "to": "uc_silver", "label": "conform: per-ERP decoding (decimals, Julian, batches)"},
        {"from": "uc_silver", "to": "uc_gold", "label": "snapshot at Customer × Item with the rule version in force"},
        {"from": "uc_gold", "to": "metric_view", "label": "governed measures"},
        {"from": "uc_gold", "to": "lakebase_serving", "label": "synced tables"},
        {"from": "lakebase_serving", "to": "app", "label": "reads (tier 1)"},
        {"from": "uc_gold", "to": "app", "label": "warehouse fallback (tier 2)"},
        {"from": "app", "to": "lakebase_app", "label": "propose / approve rules, admins, audit"},
        {"from": "lakebase_app", "to": "rules_sync", "label": "approved rule versions"},
        {"from": "rules_sync", "to": "uc_gold", "label": "append ref_nettable_rule version"},
    ]
    return {"nodes": nodes, "edges": edges}


@functools.lru_cache(maxsize=4)
def _build(key: tuple) -> dict[str, Any]:
    s = get_settings()
    specs = all_tables()
    fk_of: dict[tuple[str, str], str] = {}
    for rel in RELATIONSHIPS:
        if rel["kind"] != "fk":
            continue
        for fc, tc in zip(rel["from_columns"], rel["to_columns"]):
            fk_of.setdefault((rel["from_table"], fc), f"{rel['to_table']}.{tc}")
    tables: list[dict[str, Any]] = []
    domain_tables: dict[str, list[str]] = {d["id"]: [] for d in DOMAINS}
    for name, spec in specs.items():
        pk = _pk(name, spec)
        schema = _schema_for(spec.layer)
        store = "lakebase" if spec.layer == "lakebase" else "uc"
        dom = _domain_for(name, spec)
        domain_tables[dom].append(name)
        tables.append({
            "name": name, "layer": spec.layer, "schema": schema,
            "full_name": f"{s.lakebase_database}.{schema}.{name}" if store == "lakebase" else f"{s.catalog}.{schema}.{name}",
            "store": store, "domain": dom, "family": spec.family, "primary_key": pk,
            "columns": [{"name": c, "type": spec.raw_types.get(c, t), "desc": spec.col_desc.get(c, ""),
                         "pk": c in pk, "fk": fk_of.get((name, c))} for c, t in spec.columns.items()],
            "desc": spec.desc, "serve": spec.serve,
            "serving_name": f"{s.serving_schema}.{name}" if spec.serve else None,
        })
    domains = [{**d, "tables": domain_tables[d["id"]]} for d in DOMAINS]
    return {"domains": domains, "tables": tables, "relationships": [dict(r) for r in RELATIONSHIPS],
            "primary_keys": {t["name"]: t["primary_key"] for t in tables},
            "architecture": _architecture(),
            "schemas": {"bronze": s.bronze_schema, "silver": s.silver_schema, "gold": s.gold_schema,
                        "serving": s.serving_schema, "lakebase_app": s.app_schema, "catalog": s.catalog}}


def data_model() -> dict[str, Any]:
    s = get_settings()
    return _build((s.catalog, s.bronze_schema, s.silver_schema, s.gold_schema, s.serving_schema, s.app_schema,
                   s.app_name, s.lakebase_database))
