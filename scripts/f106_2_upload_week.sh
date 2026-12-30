#!/usr/bin/env bash
# F10.6 Script 2 of 3: upload one date range to AWS and verify the count.
# Usage: bash scripts/f106_2_upload_week.sh --start 2026-12-07 --end 2026-12-13
# Run scripts/f106_1_spin_up.sh first. Safe to re-run: done work is skipped.
set -euo pipefail
cd "$(dirname "$0")/.."
HOST="15.207.74.20"
START=""; END=""
while [ $# -gt 0 ]; do
  case "$1" in
    --start) START="$2"; shift 2;;
    --end) END="$2"; shift 2;;
    *) echo "Unknown arg: $1 (use --start YYYY-MM-DD --end YYYY-MM-DD)"; exit 2;;
  esac
done
[ -n "$START" ] && [ -n "$END" ] || { echo "Usage: bash scripts/f106_2_upload_week.sh --start YYYY-MM-DD --end YYYY-MM-DD"; exit 2; }
[ -f "$HOME/.f106-demo-token" ] || { echo "No token found. Run script 1 (spin-up) first."; exit 1; }
export F106_API_TOKEN="$(cat "$HOME/.f106-demo-token")"

cloud_points() {
  # Public /health is the prod app; the Qdrant demo app is loopback-only.
  ssh -n -i "$HOME/.ssh/id_ed25519_nse_aws" -o BatchMode=yes -o ConnectTimeout=10 \
    "ubuntu@$HOST" "curl -s -m 10 http://127.0.0.1:18001/health" \
    | python3 -c "import json,sys; print(json.load(sys.stdin).get('point_count','?'))" 2>/dev/null || echo "?"
}
echo "== Check cloud is up =="
BEFORE="$(cloud_points)"
[ "$BEFORE" != "?" ] || { echo "Cloud demo app unreachable. Run script 1 first."; exit 1; }
echo "Cloud points before: $BEFORE"

echo "== Backup the manifest (safe copy, ~1-2 min) =="
STAMP="$(date +%Y%m%d-%H%M%S)"
uv run python -c "
import sqlite3
src = sqlite3.connect('file:data/index/manifest.sqlite3?mode=ro', uri=True)
dst = sqlite3.connect('data/index/manifest.sqlite3.bak-f106-$STAMP')
src.backup(dst); dst.close(); src.close()
print('backup: data/index/manifest.sqlite3.bak-f106-$STAMP')
"

echo "== Run the week: filter -> CRISIL titles -> download -> content check -> agent review -> chunks -> upload =="
if command -v caffeinate >/dev/null 2>&1; then
  caffeinate -dimsu uv run python scripts/ingest_range_f106.py \
    --start "$START" --end "$END" --aws-url "https://$HOST"
else
  uv run python scripts/ingest_range_f106.py \
    --start "$START" --end "$END" --aws-url "https://$HOST"
fi

echo "== Verify cloud count =="
AFTER="$(cloud_points)"
echo "Cloud points after:  $AFTER  (before: $BEFORE)"
echo "Points added by the week report: eval/f106-ingest-audit.md"
echo ""
echo "UPLOAD DONE for $START..$END. Optional demo: bash scripts/f106_3_demo.sh --start $START --end $END"
