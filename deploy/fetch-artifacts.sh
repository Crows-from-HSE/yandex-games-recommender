#!/usr/bin/env bash
# Скачивает архив артефактов модели из GitHub Release в Docker-том artifacts и перезапускает api.
# Использование:
#   ./fetch-artifacts.sh                 # последний релиз
#   ./fetch-artifacts.sh model-2026-12-12
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ -f .env ]]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

REPO="${MODEL_REPO:-${GH_REPO:-Crows-from-HSE/yandex-games-recommender}}"
RELEASE_TAG="${1:-latest}"

if [[ "$RELEASE_TAG" == "latest" ]]; then
    API_URL="https://api.github.com/repos/${REPO}/releases/latest"
else
    API_URL="https://api.github.com/repos/${REPO}/releases/tags/${RELEASE_TAG}"
fi

TMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

CURL_ARGS=(-fsSL -H "Accept: application/vnd.github+json")
if [[ -n "${GITHUB_TOKEN:-}" ]]; then
    CURL_ARGS+=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
fi

echo "Читаю релиз ${RELEASE_TAG} из ${REPO}..."
RELEASE_JSON="${TMP_DIR}/release.json"
curl "${CURL_ARGS[@]}" "$API_URL" -o "$RELEASE_JSON"

ASSET_INFO="$(python3 - "$RELEASE_JSON" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assets = data.get("assets", [])
by_name = {a.get("name", ""): a.get("browser_download_url", "") for a in assets}
for ext in (".tar.gz", ".tgz", ".zip"):
    for asset in assets:
        name = asset.get("name", "")
        if name.endswith(ext):
            print(name)
            print(asset["browser_download_url"])
            print(by_name.get(f"{name}.sha256", ""))
            sys.exit(0)
sys.exit("В релизе не найден архив артефактов (.tar.gz/.tgz/.zip)")
PY
)"

ASSET_NAME="$(printf '%s\n' "$ASSET_INFO" | sed -n '1p')"
ASSET_URL="$(printf '%s\n' "$ASSET_INFO" | sed -n '2p')"
SHA_URL="$(printf '%s\n' "$ASSET_INFO" | sed -n '3p')"
ARCHIVE_PATH="${TMP_DIR}/${ASSET_NAME}"

echo "Скачиваю ${ASSET_NAME}..."
curl -fsSL "$ASSET_URL" -o "$ARCHIVE_PATH"

if [[ -n "$SHA_URL" ]]; then
    echo "Проверяю sha256..."
    curl -fsSL "$SHA_URL" -o "${ARCHIVE_PATH}.sha256"
    if command -v sha256sum >/dev/null 2>&1; then
        (cd "$TMP_DIR" && sha256sum -c "${ASSET_NAME}.sha256")
    else
        (cd "$TMP_DIR" && shasum -a 256 -c "${ASSET_NAME}.sha256")
    fi
else
    echo "В релизе нет ${ASSET_NAME}.sha256 — архив не проверен" >&2
fi

UNPACK_DIR="${TMP_DIR}/unpacked"
mkdir -p "$UNPACK_DIR"
case "$ASSET_NAME" in
    *.tar.gz|*.tgz)
        tar -xzf "$ARCHIVE_PATH" -C "$UNPACK_DIR"
        ;;
    *.zip)
        python3 -m zipfile -e "$ARCHIVE_PATH" "$UNPACK_DIR"
        ;;
    *)
        echo "Неподдерживаемый формат архива: ${ASSET_NAME}" >&2
        exit 1
        ;;
esac

SRC_DIR="$(python3 - "$UNPACK_DIR" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
for meta in root.rglob("meta.json"):
    if (meta.parent / "games.json").is_file():
        print(meta.parent)
        sys.exit(0)
sys.exit("В архиве не найдены meta.json и games.json")
PY
)"

# Узнаём фактическое имя тома artifacts из docker compose
ARTIFACTS_VOL="$(docker compose config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["volumes"]["artifacts"]["name"])')"
docker volume create "$ARTIFACTS_VOL" >/dev/null

echo "Обновляю том ${ARTIFACTS_VOL}..."
docker compose run --rm --no-deps --user 0 --entrypoint sh \
    -v "${SRC_DIR}:/src:ro" \
    -v "${ARTIFACTS_VOL}:/target:rw" \
    api -c 'find /target -mindepth 1 -maxdepth 1 -exec rm -rf {} + && cp -a /src/. /target/ && chown -R 10001:10001 /target && chmod -R a+rX /target'

echo "Перезапускаю сервис api..."
docker compose up -d --force-recreate api

echo "Проверяю /health..."
for _ in $(seq 1 20); do
    if HEALTH="$(docker compose exec -T api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).read().decode())" 2>/dev/null)"; then
        echo "$HEALTH"
        exit 0
    fi
    sleep 1
done

echo "Сервис api не ответил на /health за 20 с. Смотрите: docker compose logs --tail=50 api" >&2
exit 1
