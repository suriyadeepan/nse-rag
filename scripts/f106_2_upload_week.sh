#!/usr/bin/env bash
# F10.6 Script 2 of 3: run one date range locally, then upload + verify.
# Usage: bash scripts/f106_2_upload_week.sh --start 2026-12-07 --end 2026-12-13
#
# Order matters (operator lesson 2026-12-30): EC2 is only needed at the
# very end (upload + demo). Everything before -- filter -> CRISIL titles
# -> download -> content check -> agent reviews -> chunk/embed -- runs on
# this Mac (PAIL). So this script does the LOCAL pipeline first, then
# calls script 1 (spin-up) only when the upload is about to happen, then
# re-runs the pipeline with --aws-url (done stages skip instantly,
# only the upload + count check actually run).
# Safe to re-run: done work is skipped at every stage.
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

run_pipeline() {
  if command -v caffeinate >/dev/null 2>&1; then
    caffeinate -dimsu uv run python scripts/ingest_range_f106.py "$@"
  else
    uv run python scripts/ingest_range_f106.py "$@"
  fi
}

echo "== Backup the manifest (safe copy, ~1-2 min) =="
STAMP="$(date +%Y%m%d-%H%M%S)"
uv run python -c "
import sqlite3
src = sqlite3.connect('file:data/index/manifest.sqlite3?mode=ro', uri=True)
dst = sqlite3.connect('data/index/manifest.sqlite3.bak-f106-$STAMP')
src.backup(dst); dst.close(); src.close()
print('backup: data/index/manifest.sqlite3.bak-f106-$STAMP')
"

echo "== Stage A (local only, no EC2 yet): filter -> CRISIL titles -> download -> content check -> agent reviews -> chunk/embed =="
run_pipeline --start "$START" --end "$END"

echo "== Stage B: spin up EC2 now (only needed for upload + demo) =="
bash scripts/f106_1_spin_up.sh
export F106_API_TOKEN="$(cat "$HOME/.f106-demo-token")"

cloud_points() {
  # Public /health is the prod app; the Qdrant demo app is loopback-only.
  ssh -n -i "$HOME/.ssh/id_ed25519_nse_aws" -o BatchMode=yes -o ConnectTimeout=10 \
    "ubuntu@$HOST" "curl -s -m 10 http://127.0.0.1:18001/health" \
    | python3 -c "import json,sys; print(json.load(sys.stdin).get('point_count','?'))" 2>/dev/null || echo "?"
}
BEFORE="$(cloud_points)"
echo "Cloud points before upload: $BEFORE"

echo "== Stage C: upload (local stages skip as done) + verify =="
run_pipeline --start "$START" --end "$END" --aws-url "https://$HOST"

AFTER="$(cloud_points)"
echo "Cloud points after:  $AFTER  (before: $BEFORE)"
echo "Points added by the week report: eval/f106-ingest-audit.md"
echo ""
echo "UPLOAD DONE for $START..$END. Optional demo: bash scripts/f106_3_demo.sh --start $START --end $END"
