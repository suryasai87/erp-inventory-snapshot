"""Multi-ERP Inventory Snapshot — FastAPI backend.

Importable as ``backend`` (``app/app.py`` puts ``app/`` on ``sys.path``). Packages:

* ``backend.core``        settings, identity, errors, Lakebase pool, warehouse client, the portable SQL dialect layer,
                          THE read choke point (``core.reader``), the Lakebase app store, admins, audit
* ``backend.data``        the shipped snapshot tier (``data/snapshot/manifest.json`` + ``<table>.json.gz``)
* ``backend.views``       read views (inventory, DQ, meta) written once in the portable dialect, run on any tier
* ``backend.governance``  governed nettable rules, admin delegation, jobs, Where-it-runs links, the ER data model
* ``backend.routers``     the HTTP API (``/api/*``)
* ``backend.model``       shipped copies of ``model/*.yml`` + ``lakebase_app.sql`` (``scripts/sync_model.py``)
"""

__version__ = "1.0.0"
