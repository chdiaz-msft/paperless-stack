#!/usr/bin/env bash
set -Eeuo pipefail
cd /opt/paperless
if sudo test -d state/postgres/18; then
  echo "Database already exists; refusing to overwrite it." >&2
  exit 1
fi
chmod 700 secrets
chmod 600 secrets/*.env .env database.dump
mkdir -p state/paperless/{data,media,consume,export} state/gpt/{prompts,config,db}
sudo chown -R 1000:1000 state/gpt
docker compose config --quiet
docker compose pull --quiet
docker compose up -d --wait postgres redis tika gotenberg
docker compose exec -T postgres sh -c 'pg_restore --exit-on-error --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < database.dump
docker compose up -d --wait paperless paperless-gpt
docker compose exec -T paperless document_index reindex
docker compose up -d gateway
rm -- database.dump
echo "Migration restored. Verify HTTPS and both authentication gates before sharing."
