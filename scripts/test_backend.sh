#!/usr/bin/env bash
# Backend tests in an isolated Python 3.11 env (the Databricks Apps runtime) built from app/requirements.txt.
# Offline by default: DATABRICKS_HOST and credentials are unset; Lakebase is a throwaway local PostgreSQL
# (Homebrew postgresql@15+ or ERPINV_TEST_PG_BIN), the warehouse a fake, the snapshot tier a generated fixture.
#
#   scripts/test_backend.sh                 offline suite (tests/backend)
#   scripts/test_backend.sh -k rules        any pytest arguments
#   ERPINV_PROFILE=DEFAULT scripts/test_backend.sh -m live tests/backend/live    live tiers (your CLI user)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 scripts/sync_model.py --check || { echo "model copies drifted — run: python3 scripts/sync_model.py" >&2; exit 1; }
if [[ " $* " != *" -m live"* && "$*" != *"-m live"* ]]; then
  unset DATABRICKS_HOST DATABRICKS_TOKEN DATABRICKS_CLIENT_ID DATABRICKS_CLIENT_SECRET DATABRICKS_CONFIG_PROFILE || true
fi
ARGS=("$@")
HAS_PATH=0
for a in "${ARGS[@]+"${ARGS[@]}"}"; do [[ "$a" == tests/* ]] && HAS_PATH=1; done
[[ $HAS_PATH -eq 0 ]] && ARGS=(tests/backend "${ARGS[@]+"${ARGS[@]}"}")
exec uv run -q --no-project --python 3.11 --index-url https://pypi.org/simple/ \
  --with-requirements app/requirements.txt --with pytest==9.2.0 --with httpx==0.28.1 \
  python -m pytest -q -p no:cacheprovider -W ignore::DeprecationWarning "${ARGS[@]}"
