#!/usr/bin/env bash
# Writes .env with fresh random secrets for docker compose. Run once; it never overwrites an existing file.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -e .env ]; then
  echo ".env already exists, leaving it alone"
  exit 0
fi
umask 077
{
  echo "# Local secrets for docker compose, made by scripts/make-env.sh. Git-ignored: never commit this file."
  echo "DB_PASSWORD=$(openssl rand -hex 24)"
  echo "REDIS_PASSWORD=$(openssl rand -hex 24)"
  echo "CLAIMSTREAM_JWT_SECRET=$(openssl rand -hex 32)"
} > .env
echo "wrote .env"
