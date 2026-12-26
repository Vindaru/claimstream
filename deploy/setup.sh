#!/usr/bin/env bash
# Turns a fresh server into the ClaimStream pilot. Safe to run again: it keeps existing secrets and settings.
#   sudo ./deploy/setup.sh                       # address: <public-ip>.sslip.io
#   sudo ./deploy/setup.sh demo.example.com      # your own domain, already pointing at this server
set -euo pipefail
cd "$(dirname "$0")/.."

metadata() {  # EC2 instance metadata (IMDSv2)
  local token
  token=$(curl -fsS -m 3 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
  curl -fsS -m 3 -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1"
}

put() {  # add NAME=value to .env unless NAME is already there
  grep -q "^$1=" .env || printf '%s=%s\n' "$1" "$2" >> .env
}

./scripts/make-env.sh
if [ -n "${1:-}" ]; then
  sed -i '/^SITE_HOST=/d' .env
  put SITE_HOST "$1"
elif ! grep -q '^SITE_HOST=' .env; then
  # sslip.io is a free DNS service: 1-2-3-4.sslip.io always means 1.2.3.4, so HTTPS works without buying a domain.
  ip=$(metadata public-ipv4)
  put SITE_HOST "${ip//./-}.sslip.io"
fi
grep -q '^AWS_REGION=' .env || put AWS_REGION "${AWS_REGION:-$(metadata placement/region)}"
put AGENT_MODEL "${AGENT_MODEL:-us.anthropic.claude-haiku-4-5-20251001-v1:0}"
put USER_ID_SALT "$(openssl rand -hex 32)"
put COMPOSE_FILE docker-compose.yml:docker-compose.prod.yml

# One image at a time: two Maven builds at once can run a 4 GB machine out of memory.
for service in intake-service adjudication-service copilot-api; do
  docker compose build "$service"
done
docker compose up -d --wait
docker compose exec -T copilot-api python seed_demo.py

site=$(sed -n 's/^SITE_HOST=//p' .env)
echo
echo "Running at https://$site"
echo "Make an invite link for a tester (a code like t-01, never a name):"
echo "  sudo docker compose exec copilot-api python auth.py invite --member-id M-1001 --tester t-01 --site https://$site"
