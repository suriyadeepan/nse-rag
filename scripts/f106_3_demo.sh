#!/usr/bin/env bash
# F10.6 Script 3 of 3 (optional): 5 ready-made demo questions + open the /ui.
# Usage: bash scripts/f106_3_demo.sh --start YYYY-MM-DD --end YYYY-MM-DD
# The questions are made from that range's new documents and each one is
# test-asked against the cloud first, so all 5 are known to get an answer.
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
[ -n "$START" ] && [ -n "$END" ] || { echo "Usage: bash scripts/f106_3_demo.sh --start YYYY-MM-DD --end YYYY-MM-DD"; exit 2; }
[ -f "$HOME/.f106-demo-token" ] || { echo "No token found. Run script 1 (spin-up) first."; exit 1; }
export F106_API_TOKEN="$(cat "$HOME/.f106-demo-token")"

echo "== Point the web page at the demo app (prod routing returns when you re-run script 1) =="
scp -i "$HOME/.ssh/id_ed25519_nse_aws" -o BatchMode=yes scripts/f106_caddy_patch.py "ubuntu@$HOST:/tmp/f106_caddy_patch.py"
ssh -i "$HOME/.ssh/id_ed25519_nse_aws" -o BatchMode=yes "ubuntu@$HOST" 'bash -s' <<'REMOTE'
set -euo pipefail
sudo python3 -c "
import sys; sys.path.insert(0, '/tmp')
from f106_caddy_patch import set_generic_proxy
from pathlib import Path
f = Path('/etc/caddy/Caddyfile')
f.write_text(set_generic_proxy(f.read_text(), 18001))
print('generic proxy -> demo :18001')
"
sudo caddy validate --config /etc/caddy/Caddyfile >/dev/null || { echo "Caddyfile invalid"; exit 1; }
sudo systemctl reload caddy || sudo systemctl restart caddy
REMOTE

echo "== Making and test-asking 5 questions for $START..$END =="
uv run python scripts/f106_demo_questions.py --start "$START" --end "$END" --aws-url "https://$HOST"

echo "== Opening the demo page in your browser =="
echo "Paste the token once in the token box, then paste each question."
open "https://$HOST/ui" || echo "Open this yourself: https://$HOST/ui"
