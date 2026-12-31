#!/usr/bin/env bash
# F10.6 Script 1 of 3: spin up EC2 + cloud Qdrant + demo app, permanently.
# Safe to re-run: every step skips work that is already done.
# It NEVER applies Terraform changes on its own. If your home IP changed,
# it updates terraform.tfvars, shows you the plan, and stops. Re-run with
# CONFIRM_SG_APPLY=1 only after you have read that plan.
set -euo pipefail
cd "$(dirname "$0")/.."

INSTANCE_ID="i-0b93de5a61326db4b"
REGION="ap-south-1"
SSH_KEY="$HOME/.ssh/id_ed25519_nse_aws"
TOKEN_FILE="$HOME/.f106-demo-token"
HOST="15.207.74.20"
APP_IMAGE_ECR="025232685609.dkr.ecr.ap-south-1.amazonaws.com/nse-rag:d773d19"
TFVARS="infra/terraform/terraform.tfvars"

echo "== Step 1: check your home IP still matches the firewall =="
MY_IP="$(curl -s https://checkip.amazonaws.com)"
WANT="$(grep -E '^ssh_ingress_cidr' "$TFVARS" | sed -E 's/.*"([^"]+)".*/\1/')"
if [ "$MY_IP/32" != "$WANT" ]; then
  echo "Your IP changed: $WANT -> $MY_IP/32. Updating $TFVARS and making a Terraform plan..."
  sed -i '' -E "s#^ssh_ingress_cidr.*#ssh_ingress_cidr = \"$MY_IP/32\"#" "$TFVARS"
  (cd infra/terraform && terraform plan -out=/tmp/f106-spinup.tfplan -input=false) | tail -20
  if [ "${CONFIRM_SG_APPLY:-0}" != "1" ]; then
    echo "STOPPED for your OK. Read the plan above, then re-run:"
    echo "  CONFIRM_SG_APPLY=1 bash scripts/f106_1_spin_up.sh"
    exit 2
  fi
  (cd infra/terraform && terraform apply -input=false /tmp/f106-spinup.tfplan)
fi
echo "IP OK: $MY_IP"

echo "== Step 2: start EC2 (already-running is fine) =="
aws ec2 start-instances --instance-ids "$INSTANCE_ID" --region "$REGION" >/dev/null
STATE=""
for _ in $(seq 1 40); do
  STATE="$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" --region "$REGION" --query 'Reservations[0].Instances[0].State.Name' --output text)"
  [ "$STATE" = "running" ] && break
  sleep 5
done
echo "Instance: $STATE"

echo "== Step 3: wait for SSH, fix Caddy once, start demo app =="
SSH_OK=0
for _ in $(seq 1 40); do
  if ssh -i "$SSH_KEY" -o ConnectTimeout=5 -o BatchMode=yes "ubuntu@$HOST" true 2>/dev/null; then SSH_OK=1; break; fi
  sleep 5
done
[ "$SSH_OK" = "1" ] || { echo "SSH never came up. Check the firewall rule for $MY_IP."; exit 1; }

scp -i "$SSH_KEY" -o BatchMode=yes scripts/f106_caddy_patch.py "ubuntu@$HOST:/tmp/f106_caddy_patch.py"
scp -i "$SSH_KEY" -o BatchMode=yes scripts/f106_mkenv_ec2.py "ubuntu@$HOST:/tmp/f106_mkenv.py"
echo "== Step 3b: update the /ui page on the server (from templates/rag-ui-template.html) =="
ssh -i "$SSH_KEY" -o BatchMode=yes "ubuntu@$HOST" "sudo mkdir -p /var/www/nse-rag"
scp -i "$SSH_KEY" -o BatchMode=yes infra/ec2/ui.html "ubuntu@$HOST:/tmp/f106-ui.html"
ssh -i "$SSH_KEY" -o BatchMode=yes "ubuntu@$HOST" "sudo install -m 644 /tmp/f106-ui.html /var/www/nse-rag/ui.html"
ssh -i "$SSH_KEY" -o BatchMode=yes "ubuntu@$HOST" "APP_IMAGE_ECR=$APP_IMAGE_ECR bash -s" <<'REMOTE'
set -euo pipefail
for c in nse-qdrant-f105; do
  sudo docker inspect "$c" >/dev/null 2>&1 || { echo "MISSING container $c"; exit 1; }
  sudo docker start "$c" >/dev/null || true
done
echo "-- permanent uploads fix in Caddy (16MB for /api/ingest only)"
sudo python3 /tmp/f106_caddy_patch.py /etc/caddy/Caddyfile
sudo python3 -c "
import sys; sys.path.insert(0, '/tmp')
from f106_caddy_patch import set_generic_proxy
from pathlib import Path
f = Path('/etc/caddy/Caddyfile')
f.write_text(set_generic_proxy(f.read_text(), 18001))
print('generic proxy -> demo :18001 (only app left)')
"
if sudo caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1; then
  sudo systemctl reload caddy || sudo systemctl restart caddy
  echo "Caddy reloaded OK"
else
  echo "Caddyfile INVALID after patch - restoring first backup"
  sudo cp /etc/caddy/Caddyfile.pre-f106scripts /etc/caddy/Caddyfile
  exit 1
fi
echo "-- demo app container (uploads + /ui)"
sudo docker network inspect f106net >/dev/null 2>&1 || sudo docker network create f106net >/dev/null
sudo docker network connect f106net nse-qdrant-f105 2>/dev/null || true
if sudo docker ps --format '{{.Names}}' | grep -qx nse-rag-f106demo; then
  echo "Demo container already running; keeping it and its token."
else
  sudo docker rm -f nse-rag-f106demo >/dev/null 2>&1 || true
  if ! sudo docker image inspect "$APP_IMAGE_ECR" >/dev/null 2>&1; then
    aws ecr get-login-password --region ap-south-1 | sudo docker login --password-stdin 025232685609.dkr.ecr.ap-south-1.amazonaws.com >/dev/null
    sudo docker pull "$APP_IMAGE_ECR" >/dev/null
  fi
  python3 /tmp/f106_mkenv.py
  sudo docker run -d --name nse-rag-f106demo --restart unless-stopped --network f106net -p 127.0.0.1:18001:8000 --env-file /tmp/f106demo.env "$APP_IMAGE_ECR" >/dev/null
  echo "Demo container started on loopback :18001"
fi
for _ in $(seq 1 20); do
  curl -s http://127.0.0.1:6333/collections/f104_chunks_768 >/tmp/f106_coll.json && grep -q points_count /tmp/f106_coll.json && break
  sleep 3
done
sudo python3 -c "import json; d=json.load(open('/tmp/f106_coll.json')); print('cloud points:', d['result']['points_count'])"
REMOTE

echo "== Step 4: save demo token on this Mac (never printed) =="
if ssh -i "$SSH_KEY" -o BatchMode=yes "ubuntu@$HOST" 'sudo test -f /tmp/f106token' 2>/dev/null; then
  ssh -i "$SSH_KEY" -o BatchMode=yes "ubuntu@$HOST" 'sudo cat /tmp/f106token' > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
  ssh -i "$SSH_KEY" -o BatchMode=yes "ubuntu@$HOST" 'sudo rm -f /tmp/f106token /tmp/f106demo.env /tmp/f106_coll.json /tmp/f106_caddy_patch.py /tmp/f106_mkenv.py'
  echo "Token saved to ~/.f106-demo-token"
else
  echo "Reusing existing token (demo container was already up)."
  [ -f "$TOKEN_FILE" ] || { echo "No token file. Remove demo container and re-run."; exit 1; }
fi

echo "== Step 5: verify (demo health on loopback, uploads route public) =="
TOKEN="$(cat "$TOKEN_FILE")"
for _ in $(seq 1 12); do
  DEMO_POINTS="$(ssh -n -i "$SSH_KEY" -o BatchMode=yes "ubuntu@$HOST"     "curl -s -m 10 http://127.0.0.1:18001/health"     | python3 -c "import json,sys; print(json.load(sys.stdin).get('point_count','?'))" 2>/dev/null || echo '?')"
  [ "$DEMO_POINTS" != "?" ] && break
  sleep 5
done
echo "Demo/Qdrant points: $DEMO_POINTS"
CODE="502"
for _ in $(seq 1 12); do
  CODE="$(curl -s -m 15 -o /dev/null -w '%{http_code}' -X POST "https://$HOST/api/ingest" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{}')"
  [ "$CODE" != "502" ] && break
  sleep 5
done
echo "Uploads route: HTTP $CODE (400 or 422 = alive; 502/404 = broken)"
if [ "$CODE" = "502" ] || [ "$CODE" = "404" ]; then echo "FAIL: uploads route down."; exit 1; fi
echo ""
echo "SPIN-UP DONE. Next: bash scripts/f106_2_upload_week.sh --start YYYY-MM-DD --end YYYY-MM-DD"
