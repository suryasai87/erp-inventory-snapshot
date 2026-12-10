#!/usr/bin/env bash
# Deploy the Multi-ERP Inventory Snapshot to a workspace.
#
#   scripts/deploy.sh                       full: model copy → UI → bundle → setup job → app → verify
#   scripts/deploy.sh --code-only           UI + app code only (no setup job)
#   scripts/deploy.sh --skip-setup          bundle + app, but don't run the setup job
#   scripts/deploy.sh -t dev -p DEFAULT
#
# Order matters: the bundle creates the Lakebase project and the app (and so its service principal) before
# the setup job's lakebase_setup task registers that SP's Postgres role and grants.
set -euo pipefail

TARGET=dev
PROFILE=DEFAULT
VERIFY_PROFILE=""
CODE_ONLY=false
SKIP_SETUP=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    -t|--target) TARGET="$2"; shift 2 ;;
    -p|--profile) PROFILE="$2"; shift 2 ;;
    --verify-profile) VERIFY_PROFILE="$2"; shift 2 ;;   # OAuth profile for app-URL checks (app proxies reject PATs)
    --code-only) CODE_ONLY=true; shift ;;
    --skip-setup) SKIP_SETUP=true; shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
DB="databricks -p $PROFILE"
log() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }

summary_json() { $DB bundle summary -t "$TARGET" -o json; }
var_of() { summary_json | python3 -c "import json,sys; print(json.load(sys.stdin)['variables']['$1']['value'])"; }
job_id() { summary_json | python3 -c "import json,sys; print(json.load(sys.stdin)['resources']['jobs']['$1']['id'])"; }

log "1/6 model contracts → app/backend/model"
python3 scripts/sync_model.py

log "2/6 frontend build → app/static"
( cd frontend && npm ci --no-audit --no-fund && npm run build )
test -f app/static/index.html || { echo "UI build did not produce app/static/index.html" >&2; exit 1; }

log "3/6 bundle validate + deploy (-t $TARGET)"
$DB bundle validate -t "$TARGET" >/dev/null
$DB bundle deploy -t "$TARGET"
APP_NAME="$(var_of app_name)"

if [[ "$CODE_ONLY" == false && "$SKIP_SETUP" == false ]]; then
  log "4/6 setup job (reference → history landing → conform → snapshot → DQ → verify → metric view ∥ Lakebase)"
  SETUP_ID="$(job_id erpinv_setup)"
  RUN_ID="$($DB jobs run-now --json "{\"job_id\": $SETUP_ID, \"idempotency_token\": \"deploy-$(date +%s)\"}" --no-wait -o json \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["run_id"])')"
  echo "setup run $RUN_ID"
  while true; do
    STATE="$($DB jobs get-run "$RUN_ID" -o json | python3 -c 'import json,sys; s=json.load(sys.stdin)["state"]; print(s.get("result_state") or s["life_cycle_state"])')"
    case "$STATE" in
      SUCCESS) echo "setup: SUCCESS"; break ;;
      FAILED|TIMEDOUT|CANCELED|INTERNAL_ERROR|SKIPPED) echo "setup: $STATE" >&2; exit 1 ;;
      *) sleep 30 ;;
    esac
  done
else
  log "4/6 setup job skipped"
fi

log "5/6 app deploy + start"
$DB bundle run erpinv_app -t "$TARGET"

log "6/6 verify RUNNING + 200"
URL="$($DB apps get "$APP_NAME" -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["url"])')"
TOKEN="$(databricks -p "${VERIFY_PROFILE:-$PROFILE}" auth token -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
for i in $(seq 1 30); do
  STATUS="$($DB apps get "$APP_NAME" -o json | python3 -c 'import json,sys; a=json.load(sys.stdin); print(a.get("app_status",{}).get("state"), a.get("compute_status",{}).get("state"))')"
  CODE_ROOT="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$URL/")"
  CODE_HEALTH="$(curl -s -o /tmp/erpinv_health.json -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$URL/api/health")"
  echo "app: $STATUS  /: $CODE_ROOT  /api/health: $CODE_HEALTH"
  if [[ "$STATUS" == "RUNNING ACTIVE" && "$CODE_ROOT" == 200 && "$CODE_HEALTH" == 200 ]]; then
    python3 -m json.tool /tmp/erpinv_health.json | head -30
    echo "✅ $URL"
    exit 0
  fi
  sleep 10
done
echo "app did not become healthy" >&2
exit 1
