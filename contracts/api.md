# API contract (FastAPI, prefix `/api`)

Rules for every endpoint:
- **Reads never 5xx.** One choke point (`app/backend/core/reader.py`) tries Lakebase serving (`erp_inv_serving`) →
  warehouse (UC gold) → shipped snapshot (`app/backend/data/snapshot/*.json.gz`). Every read response carries
  `"source": {"tier": "lakebase" | "warehouse" | "snapshot", "detail": str, "as_of": "YYYY-MM-DD"}`.
  The snapshot tier covers the latest date + 90-day aggregates only; date params outside it return an empty
  result plus `source.detail` saying so (never an error).
- **Writes fail loudly**, in order: 400 validation → 503 store down / `ERPINV_ALLOW_MUTATIONS=false` → 403 not allowed → 409 conflict/stale.
  Error body: `{"error": {"code": str, "message": str}}`.
- Identity: `X-Forwarded-Email` (Databricks Apps); local dev falls back to `ERPINV_DEV_USER`.
- Dates are ISO `YYYY-MM-DD`; `date` defaults to the latest snapshot date. Numbers are JSON numbers (quantities 4 dp, USD 2 dp).
- `source_system` ∈ JDE_APAC, JDE_AMER, JDE_EMEA, ORA_INTL, ORA_AMER, SAP_S4; `category` ∈ FG, RM, WIP;
  `holding` ∈ CUSTOMER_CONSIGNMENT, INTERNAL. Multi-value filters are comma-separated.

## Platform
| Method | Path | Response |
|---|---|---|
| GET | `/api/health` | `{"status":"ok","version":str,"tiers":{"lakebase":bool,"warehouse":bool,"snapshot":bool}}` |
| GET | `/api/me` | `{"email":str,"is_admin":bool,"admin_source":"deployer"\|"bootstrap"\|"granted"\|null}` |
| GET | `/api/meta` | `{"latest_date","dates":[str],"sources":[{source_system,source_name,platform,release,region,latest_extract_date,sort_order}],"categories":[..],"holding_types":[..],"stock_statuses":[{stock_status,precedence,label,fact_column}],"rule_version":int,"source":{}}` |
| GET | `/api/platform/resources` | `{"groups":[{"title":str,"links":[{"label":str,"url":str,"kind":str}]}],"note":"Opening a link uses your own permissions."}` — built at request time from env + `app_settings`; never fails |
| GET | `/api/data-model` | ER payload for the explorer: `{"domains":[{id,label,tables:[..]}],"tables":[{name,layer,schema,primary_key:[..],columns:[{name,type,desc,pk,fk}],desc,serve}],"relationships":[{from_table,from_columns,to_table,to_columns,label}],"architecture":{"nodes":[..],"edges":[..]}}` — generated from `model/*.yml` (shipped copy in `app/backend/model/`) |

## Inventory reads
| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/api/overview` | `date`, `source_system?`, `category?` | `{"date","kpis":{"on_hand_value_usd","nettable_value_usd","non_nettable_value_usd","nettable_pct","on_hand_qty","nettable_qty","expiring_30d_qty","customers","items","rows"},"matrix":[{"source_system","category","on_hand_qty","nettable_qty","on_hand_value_usd","nettable_value_usd","nettable_pct"}],"by_status":[{"stock_status","label","qty","value_usd_est"}],"by_holding":[{"holding_type","on_hand_value_usd","nettable_value_usd"}],"freshness":[{"source_system","status","effective_extract_date"}],"source":{}}` |
| GET | `/api/trend` | `from?` (default latest−89), `to?`, `source_system?`, `category?`, `holding?` | `{"series":[{"date","on_hand_qty","nettable_qty","on_hand_value_usd","nettable_value_usd","non_nettable_value_usd","carried_forward":bool}],"by_source":[{"date","source_system","on_hand_value_usd","nettable_value_usd"}],"source":{}}` (from `agg_inventory_daily`) |
| GET | `/api/snapshot` | `date`, `source_system?`, `category?`, `holding?`, `customer?` (key or text), `item?` (key or text), `non_nettable_only?` bool, `sort?` (col), `dir?` asc\|desc, `page?` (1), `page_size?` (50, max 500) | `{"date","total":int,"page","page_size","totals":{on_hand_qty,nettable_qty,non_nettable_qty,on_hand_value_usd,nettable_value_usd},"rows":[{fact columns + "customer_name","item_number","item_description","franchise","source_name"}],"source":{}}` |
| GET | `/api/snapshot/export.csv` | same filters as `/api/snapshot` (cap 50,000 rows) | `text/csv` attachment |
| GET | `/api/snapshot/row` | `date`, `source_system`, `customer_key`, `item_key`, `category` | `{"row":{…}|null,"status_breakdown":[{"stock_status","label","qty","is_nettable"}],"history":[{"date","on_hand_qty","nettable_qty"}],"lots":[{org_code,location_code,lot_number,lot_expiry_date,stock_status,source_status_code,qty,value_usd}],"lots_note":str,"source":{}}` — lots only for the latest date (`inv_position_latest`) |
| GET | `/api/customers` | `date`, `source_system?`, `q?`, `include_internal?` (false), `page?`, `page_size?` | `{"total","rows":[{"customer_key","customer_name","source_system","global_customer_id","global_customer_name","country","customer_type","items","on_hand_qty","nettable_qty","on_hand_value_usd","nettable_value_usd","expiring_30d_qty","expired_qty"}],"source":{}}` |
| GET | `/api/customers/{customer_key}` | `date` | `{"customer":{dim},"kpis":{…},"items":[fact rows for that customer + item attrs],"siblings":[other customer_keys with the same global_customer_id + their totals],"source":{}}` |
| GET | `/api/items` | `date`, `source_system?`, `category?`, `q?`, `page?`, `page_size?` | `{"total","rows":[{"item_key","item_number","item_description","source_system","inventory_category","franchise","global_item_id","customers","on_hand_qty","nettable_qty","on_hand_value_usd","nettable_value_usd"}],"source":{}}` |
| GET | `/api/items/{item_key}` | `date` | `{"item":{dim},"kpis":{…},"by_customer":[…],"global":[same global_item_id across ERPs: {source_system,item_key,item_number,on_hand_qty,nettable_qty,on_hand_value_usd}],"history":[{"date","on_hand_qty","nettable_qty"}],"source":{}}` |

## Data quality
| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/api/dq/audit` | `from?`, `to?` | `{"rows":[snapshot_load_audit rows],"source":{}}` |
| GET | `/api/dq/checks` | `date` | `{"date","summary":{"pass","warn","fail"},"rows":[dq_check_result rows],"source":{}}` |

## Governed nettable rules (Lakebase `erpinv_app`)
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/api/rules` | — | `{"rule_version":int,"rules":[{source_system,holding_type,stock_status,is_nettable,rationale,rule_version,updated_by,updated_at}],"pending":[requests],"store":"lakebase"\|"unavailable"}` (read: if Lakebase is down, serve the UC `ref_nettable_rule` latest version read-only with `store:"unavailable"`) |
| POST | `/api/rules/requests` | `{"source_system","holding_type","stock_status","proposed_is_nettable":bool,"reason":str (≥10 chars)}` | 201 `{request}` incl. `impact` — any signed-in user; 409 if an identical PENDING request exists or proposal = current |
| GET | `/api/rules/requests` | `status?` | `{"rows":[requests]}` |
| GET | `/api/rules/requests/{id}/preview` | — | `{"impact":{"snapshot_date","delta_nettable_qty","delta_nettable_value_usd","affected_rows","affected_customers","affected_items","by_category":[{category,delta_qty,delta_value_usd}]}}` computed exactly from `inv_position_latest` |
| POST | `/api/rules/requests/{id}/approve` | `{"comment":str}` | 200 `{request, "rule_version":new}` — admin only (403); 409 if not PENDING or `base_rule_version` ≠ current (request → STALE); when `ERPINV_REQUIRE_SECOND_APPROVER=true` the requester cannot approve (403). One transaction: `SELECT … FOR UPDATE`, bump version, update rule row, insert rule_version, audit. |
| POST | `/api/rules/requests/{id}/reject` | `{"comment":str}` | 200 `{request}` — admin only |
| POST | `/api/rules/requests/{id}/withdraw` | — | 200 — requester only |
| GET | `/api/rules/history` | — | `{"versions":[{rule_version,approved_by,approved_at,summary,request_id}]}` |

## Admin
| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/api/admin/admins` | — | `{"admins":[{email,source:"deployer"\|"bootstrap"\|"granted",granted_by,granted_at,reason,removable:bool}]}` (admin only) |
| GET | `/api/admin/workspace-users` | `q` | `{"users":[{userName,displayName}],"source":"scim"\|"none","reason"?}` (SCIM as app SP, 20 max) |
| POST | `/api/admin/admins` | `{"email","reason"}` | 201 — any email domain allowed (warn if not a workspace user) |
| DELETE | `/api/admin/admins/{email}` | `{"reason"}` | 200; 409 for deployer/bootstrap or the last admin |
| GET | `/api/admin/audit` | `limit?` | `{"rows":[audit_event]}` |
| POST | `/api/admin/refresh` | `{"snapshot_date"?: str, "reason": str}` | 202 `{"run_id","run_url"}` — triggers the daily job with `skip_landing=true` for that date (re-snapshot with current rules) |
| GET | `/api/admin/runs` | — | `{"runs":[{run_id,state,result,start_time,end_time,run_url,snapshot_date}]}` (last 10 of the daily job) |

## Shipped snapshot (third read tier) — format shared by `scripts/export_snapshot.py` (data) and `core/reader.py` (backend)
Directory `app/backend/data/snapshot/`:
- `manifest.json` — `{"exported_at": iso, "latest_date": "YYYY-MM-DD", "catalog": str, "tables": {"<name>": <row count>}}`
- `<name>.json.gz` — gzip of `{"table": "<name>", "columns": ["col", …], "rows": [[v, …], …]}`; dates as ISO strings,
  decimals as JSON numbers, booleans as JSON booleans.
- Tables: `fact_inventory_snapshot_daily` (latest date only), `agg_inventory_daily` (all dates), `inv_position_latest`,
  `snapshot_load_audit` (all), `dq_check_result` (latest 14 dates), `dim_item`, `dim_customer`, `dim_erp_source`,
  `dim_stock_status`, `ref_nettable_rule` (all versions), `ref_item_category_map`, `ref_source_status_map`,
  `ref_source_system`. Total ≤ 15 MB compressed.

## Fixed names shared by all tracks
- Bundle resource keys: app `erpinv_app`, jobs `erpinv_setup` and `erpinv_daily`, Lakebase project `erpinv_lakebase`.
- Daily job parameters: `snapshot_date` (default empty = today UTC), `skip_landing` (`false` | `true`).
- Setup job parameters: `history_start`, `history_end`.
- Postgres: synced tables in schema `erp_inv_serving` with the UC table names; app tables in `erpinv_app`
  (DDL `model/lakebase_app.sql`).
- UC `erp_inv_gold.app_settings` keys: `setup_job_id`, `daily_job_id`, `lakebase_project`, `lakebase_endpoint_host`,
  `metric_view`, `history_start`, `history_end`.
