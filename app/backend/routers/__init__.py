"""HTTP API (``/api/*``) — see contracts/api.md."""
from __future__ import annotations

from backend.routers import admin, dq, inventory, platform, rules

ROUTERS = [platform.router, inventory.router, dq.router, rules.router, admin.router]
