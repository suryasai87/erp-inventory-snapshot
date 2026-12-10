"""CSV export, the sort-column whitelist and parameter binding (user input never reaches SQL text)."""
from __future__ import annotations

import csv
import io
from urllib.parse import quote

import pytest
from conftest import needs_pg
from fixtures import inventory_fixture as fx


def _rows(body: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(body)))


@needs_pg
def test_csv_export_matches_the_grid(client, stores, data):
    r = client.get("/api/snapshot/export.csv", params={"source_system": "SAP_S4", "sort": "item_key", "dir": "asc"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == 'attachment; filename="inventory_snapshot_2026-12-09.csv"'
    assert r.headers["X-Erpinv-Source-Tier"] == "lakebase" and r.headers["X-Erpinv-Truncated"] == "false"
    rows = _rows(r.text)
    fact = [f for f in data["fact_inventory_snapshot_daily"] if f["snapshot_date"] == fx.LATEST and f["source_system"] == "SAP_S4"]
    assert len(rows) == len(fact) == int(r.headers["X-Erpinv-Rows"])
    from backend.core import catalog

    assert list(rows[0]) == catalog.fact_columns() + ["customer_name", "item_number", "item_description", "franchise",
                                                      "source_name"]
    assert [x["item_key"] for x in rows] == sorted(x["item_key"] for x in rows)
    assert {x["is_carried_forward"] for x in rows} == {"false"}
    grid = client.get("/api/snapshot", params={"source_system": "SAP_S4", "sort": "item_key", "dir": "asc",
                                               "page_size": 500}).json()
    assert [x["item_key"] for x in rows] == [x["item_key"] for x in grid["rows"]]
    assert float(rows[0]["on_hand_qty"]) == grid["rows"][0]["on_hand_qty"]


def test_csv_export_from_the_snapshot_tier(client):
    r = client.get("/api/snapshot/export.csv", params={"customer": "Northlake"})
    assert r.status_code == 200 and r.headers["X-Erpinv-Source-Tier"] == "snapshot"
    rows = _rows(r.text)
    assert rows and {x["customer_name"] for x in rows} == {"Northlake Health System"}


@pytest.mark.parametrize("sort", ["on_hand_qty; DROP TABLE x", "f.on_hand_qty", "(SELECT 1)", "1", "on_hand_qty desc",
                                  "customer_name, (select pg_sleep(5))", "position_id", ""])
def test_sort_whitelist_rejects_anything_else(client, sort):
    if sort == "":
        assert client.get("/api/snapshot", params={"sort": sort}).status_code == 200   # empty = default sort
        return
    r = client.get("/api/snapshot", params={"sort": sort})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_sort"
    assert client.get("/api/snapshot/export.csv", params={"sort": sort}).status_code == 400


@needs_pg
def test_user_text_is_bound_never_interpolated(client, stores):
    stores.lakebase(False)                                   # run on the warehouse fake, which records statements
    nasty = "O'Brien%_\\'; DROP TABLE dim_item; --"
    for path, params in [("/api/snapshot", {"customer": nasty}), ("/api/snapshot", {"item": nasty}),
                         ("/api/customers", {"q": nasty}), ("/api/items", {"q": nasty}),
                         ("/api/customers/" + quote(nasty, safe=""), {}), ("/api/items/" + quote(nasty, safe=""), {})]:
        r = client.get(path, params=params)
        assert r.status_code == 200, (path, r.text)
        assert r.json()["source"]["tier"] == "warehouse"
    statements = "\n".join(stores.fake.statement_execution.statements)
    assert "O'Brien" not in statements and "DROP TABLE" not in statements
    # LIKE wildcards in user text are literal: "%" alone matches nothing instead of everything
    assert client.get("/api/customers", params={"q": "%"}).json()["total"] == 0
    assert client.get("/api/customers", params={"q": "c_"}).json()["total"] == 0      # a wildcard _ would match "c1"
    assert client.get("/api/customers", params={"q": "c1"}).json()["total"] > 0
