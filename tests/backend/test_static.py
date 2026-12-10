"""The monolith serves the built UI: index.html at /, hashed bundles under /_app (immutable), real files in static/,
the SPA fallback for client routes, JSON 404s for /api, no path traversal."""
from __future__ import annotations

import pytest


@pytest.fixture
def ui(tmp_path, monkeypatch):
    import app as app_module

    static = tmp_path / "static"
    (static / "_app").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>ui</title><script src='/_app/index-abc.js'></script>")
    (static / "_app" / "index-abc.js").write_text("console.log('ui')")
    (static / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("outside")
    monkeypatch.setattr(app_module, "STATIC_DIR", static)
    from fastapi.testclient import TestClient

    return TestClient(app_module.create_app())


def test_index_assets_and_spa_fallback(ui):
    r = ui.get("/")
    assert r.status_code == 200 and "<title>ui</title>" in r.text and r.headers["cache-control"] == "no-cache"
    a = ui.get("/_app/index-abc.js")
    assert a.status_code == 200 and "immutable" in a.headers["cache-control"]
    assert ui.get("/favicon.svg").text == "<svg/>"
    for route in ("/overview", "/customers/SAP_S4%7CC1", "/admin/rules"):
        s = ui.get(route)
        assert s.status_code == 200 and "<title>ui</title>" in s.text, route
    missing = ui.get("/_app/gone-123.js")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


def test_api_404_stays_json_and_no_traversal(ui):
    r = ui.get("/api/does-not-exist")
    assert r.status_code == 404 and r.json() == {"error": {"code": "not_found", "message": "no API route /api/does-not-exist"}}
    assert ui.post("/api/nope", json={}).status_code == 404
    t = ui.get("/..%2Fsecret.txt")
    assert "outside" not in t.text


def test_without_a_build_root_answers_a_notice(tmp_path, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, "STATIC_DIR", tmp_path / "nothing")
    from fastapi.testclient import TestClient

    r = TestClient(app_module.create_app()).get("/")
    assert r.status_code == 200 and "/api/health" in r.text
