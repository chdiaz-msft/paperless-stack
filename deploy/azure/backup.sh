#!/usr/bin/env bash
set -Eeuo pipefail
cd /opt/paperless
umask 077
mkdir -p backups
destination="backups/$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
temporary="$(mktemp -d)"
trap 'rm -rf -- "$temporary"' EXIT
resume() {
  docker compose start paperless paperless-gpt
}
docker compose stop paperless-gpt paperless
trap 'resume; rm -rf -- "$temporary"' EXIT
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$temporary/database.dump"
sudo tar -czf - --exclude='state/paperless/data/log' \
  state/paperless state/gpt secrets .env compose.yaml Caddyfile backup.sh restore.sh backup.env \
  -C "$temporary" database.dump > "$destination"
resume
trap 'rm -rf -- "$temporary"' EXIT
if [[ ! -f backup.env ]]; then
  echo "Missing backup.env with BACKUP_CONTAINER_URL; refusing local-only backup success." >&2
  exit 1
fi
source backup.env
token="$(curl --fail --silent --show-error --noproxy '*' \
  -H Metadata:true \
  'http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https%3A%2F%2Fstorage.azure.com%2F' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
curl --fail --silent --show-error --retry 3 --max-time 300 \
  -X PUT -H "Authorization: Bearer $token" \
  -H "x-ms-version: 2023-11-03" -H "x-ms-blob-type: BlockBlob" \
  --data-binary "@$destination" \
  "${BACKUP_CONTAINER_URL:?Set BACKUP_CONTAINER_URL}/$(basename "$destination")"
unset token
find backups -maxdepth 1 -type f -name '*.tar.gz' -mtime +7 -delete
printf 'Backup saved locally and to private Azure Blob Storage: %s\n' "$destination"
