#!/usr/bin/env bash
# Горячий бэкап SQLite-базы из контейнера api (безопасен при активном WAL).
# Использование:
#   ./backup-db.sh
#   BACKUP_DIR=/var/backups/yagames RETENTION_DAYS=14 ./backup-db.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

BACKUP_DIR="${BACKUP_DIR:-${SCRIPT_DIR}/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
STAMP="$(date -u +%Y%m%d-%H%M%S)"
TMP_IN_CONTAINER="/tmp/backup-${STAMP}.sqlite3"
OUT_RAW="${BACKUP_DIR}/app-${STAMP}.sqlite3"
OUT_GZ="${OUT_RAW}.gz"

mkdir -p "$BACKUP_DIR"

docker compose exec -T api python - "$TMP_IN_CONTAINER" <<'PY'
import os, sqlite3, sys
db_path = os.environ.get("DB_PATH", "/app/data/app.sqlite3")
dest_path = sys.argv[1]
src = sqlite3.connect(db_path)
dst = sqlite3.connect(dest_path)
try:
    src.backup(dst)
finally:
    dst.close()
    src.close()
PY

trap 'docker compose exec -T api rm -f "$TMP_IN_CONTAINER" >/dev/null 2>&1 || true' EXIT

docker compose cp "api:${TMP_IN_CONTAINER}" "$OUT_RAW"
gzip -9 "$OUT_RAW"

find "$BACKUP_DIR" -type f -name 'app-*.sqlite3.gz' -mtime "+${RETENTION_DAYS}" -delete
echo "Бэкап сохранен: ${OUT_GZ}"
