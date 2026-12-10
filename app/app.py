"""Multi-ERP Inventory Snapshot — FastAPI monolith (Databricks Apps entry point: ``python app.py``).

* ``/api/*``   the API (``backend.routers``); unknown ``/api`` paths answer a JSON 404.
* ``/``        the built React UI from ``app/static`` (``frontend`` builds there with Vite ``base: "/"``,
               ``build.assetsDir: "_app"``): hashed bundles under ``/_app/*`` (immutable cache), any other real file
               in ``static/`` as is, and ``index.html`` (no-cache) for every other path so client routes survive a
               refresh. Registered AFTER every API route. Without a build, ``/`` answers a short HTML notice.
* startup      a background thread probes the Lakebase app schema (``core.appstore``) and warms the pool; a store
               outage never blocks or crashes startup — it is reported by ``/api/health``.
* errors       ``AppError`` → ``{"error": {"code", "message"}}`` with its status; request validation → 400; an
               unexpected error on a GET ``/api`` read answers 200 with a ``source`` saying why (reads never 5xx).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402

from backend.core.config import get_settings  # noqa: E402
from backend.core.errors import AppError  # noqa: E402
from backend.core.jsonutil import today_utc  # noqa: E402
from backend.routers import ROUTERS  # noqa: E402

logging.basicConfig(level=os.environ.get("ERPINV_LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("erpinv.app")
STATIC_DIR = APP_DIR / "static"
ASSETS_DIR = "_app"
IMMUTABLE = "public, max-age=31536000, immutable"


def _startup_in_background() -> None:
    def run() -> None:
        try:
            from backend.core import appstore

            appstore.check()
        except Exception:  # noqa: BLE001 — best effort only
            log.info("startup app-store check failed", exc_info=True)

    threading.Thread(target=run, name="erpinv-startup", daemon=True).start()


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.environ.get("ERPINV_SKIP_STARTUP_CHECK", "").lower() not in ("1", "true"):
        _startup_in_background()
    yield
    try:
        from backend.core import lakebase

        lakebase.close()
    except Exception:  # noqa: BLE001
        log.debug("pool shutdown failed", exc_info=True)


def _error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Multi-ERP Inventory Snapshot", version=settings.version, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(exc.body(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for e in exc.errors()[:5]:
            loc = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query", "path"))
            parts.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
        return _error("validation", "; ".join(parts) or "invalid request", 400)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, f"http_{exc.status_code}")
        return _error(code, str(exc.detail), exc.status_code)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        if request.method == "GET" and request.url.path.startswith("/api/"):
            return JSONResponse({"source": {"tier": "snapshot", "as_of": today_utc(),
                                            "detail": f"unexpected error ({type(exc).__name__}) — empty result"}},
                                status_code=200)
        return _error("internal", f"unexpected error ({type(exc).__name__})", 500)

    for r in ROUTERS:
        app.include_router(r)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def _api_not_found(rest: str) -> JSONResponse:
        return _error("not_found", f"no API route /api/{rest}", 404)

    @app.get("/{full_path:path}", include_in_schema=False)
    def _spa(full_path: str):
        root = STATIC_DIR.resolve()
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_file() and root in candidate.parents:
                immutable = candidate.parent == (root / ASSETS_DIR) or (root / ASSETS_DIR) in candidate.parents
                return FileResponse(candidate, headers={"Cache-Control": IMMUTABLE if immutable else "no-cache"})
            if full_path.startswith(f"{ASSETS_DIR}/"):
                return _error("not_found", f"no asset /{full_path}", 404)
        index = root / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse("<!doctype html><title>Multi-ERP Inventory Snapshot</title>"
                            "<body style='font-family:system-ui;padding:2rem'><h1>Multi-ERP Inventory Snapshot</h1>"
                            "<p>The API is running (<a href='/api/health'>/api/health</a>, "
                            "<a href='/api/docs'>/api/docs</a>). The web UI has not been built into "
                            "<code>app/static</code> for this deployment yet.</p></body>")

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    # Databricks Apps injects DATABRICKS_APP_PORT (bind it, or the proxy answers 502); ERPINV_PORT is for local runs.
    port = int(os.environ.get("DATABRICKS_APP_PORT") or os.environ.get("ERPINV_PORT") or "8000")
    uvicorn.run(app, host="0.0.0.0", port=port, workers=1,
                log_level=os.environ.get("ERPINV_LOG_LEVEL", "info").lower(), proxy_headers=True,
                forwarded_allow_ips="*")
