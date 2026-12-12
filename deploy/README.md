# Деплой демо-стенда

Образ приложения собирается из корневого [Dockerfile](../Dockerfile) (сборка фронтенда на Bun → Python 3.12 slim с `uv sync --frozen --no-dev --group serve`, без `torch` и `playwright`, пользователь `app` uid `10001`). Сырые данные и веса моделей в образ не попадают: артефакты лежат в отдельном Docker-томе `artifacts`, SQLite — в томе `db`.

CD ([.github/workflows/cd.yml](../.github/workflows/cd.yml)) после каждого merge в `master` публикует `ghcr.io/crows-from-hse/yandex-games-recommender:latest` и `:sha-<commit>`, затем обновляет стенд по SSH.

## 1. Подготовка сервера с нуля

Требования:
- 2–4 vCPU и 4 ГБ RAM, лучше 8 ГБ;
- Ubuntu 24.04 или Debian 12;
- A/AAAA-запись домена на IP сервера, открытые порты `80` и `443`.

Замер на стенде (4 vCPU / 8 ГБ):
- API с полной моделью — около 0,5 ГБ;
- окно игры (`game-browser`, Chromium) — около 0,6 ГБ без открытых игр и до ~0,8 ГБ на каждую открытую игру.

Сколько игр одновременно и сколько памяти отдать окну игры, задают `BROWSER_MAX_SESSIONS` и `BROWSER_MEM_LIMIT` в `.env`. Лимит нужен, чтобы при нехватке памяти перезапустилось окно игры, а не API.

```bash
# Установка Docker Engine и Compose plugin (root)
curl -fsSL https://get.docker.com | sh

# Пользователь deploy с доступом только к Docker и каталогу стенда
useradd --create-home --shell /bin/bash deploy
usermod -aG docker deploy
install -d -m 755 -o deploy -g deploy /opt/yandex-games-recommender

# Ключ только для CD (генерируется на вашей машине: ssh-keygen -t ed25519 -f deploy_key -N "")
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
cat deploy_key.pub >> /home/deploy/.ssh/authorized_keys
chmod 600 /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys
```

Скопируйте файлы из `deploy/` в `/opt/yandex-games-recommender/` на сервере и создайте `.env`:

```bash
cd /opt/yandex-games-recommender
cp .env.example .env
# Впишите реальный домен в DEMO_DOMAIN и DEMO_URL
chmod +x fetch-artifacts.sh backup-db.sh
```

Если репозиторий или пакет в GHCR приватный, выполните один раз от пользователя `deploy`:

```bash
echo "<GHCR_READ_PAT>" | docker login ghcr.io -u <github-user> --password-stdin
```

## 2. Переменные и секреты GitHub

В настройках репозитория (**Settings → Secrets and variables → Actions**):

- **Variables:**
  - `DEPLOY_HOST` — IP или домен сервера;
  - `DEMO_URL` — полный HTTPS-адрес стенда (`https://demo.example.org`);
  - `DEPLOY_USER` — `deploy` (по умолчанию);
  - `DEPLOY_PATH` — `/opt/yandex-games-recommender` (по умолчанию).
- **Secrets:**
  - `DEPLOY_SSH_KEY` — приватный ключ `deploy_key`;
  - `DEPLOY_KNOWN_HOSTS` — вывод команды `ssh-keyscan -H <DEPLOY_HOST>`.

## 3. Выкладка и обновление модели

Модель и образ обновляются независимо. Подробности сборки и публикации — в [docs/model-release.md](../docs/model-release.md). На машине с датасетом:

```bash
uv run python -m recommender sequence --out data/eval/cache/sasrec.npz
uv run python -m recommender build --out data/release/model --ranker --sequence data/eval/cache/sasrec.npz
scripts/model_release.sh publish data/release/model
```

`model_release.sh publish` упаковывает артефакты в `model-YYYY-MM-DD.tar.gz`, считает `.sha256` и создаёт GitHub Release `model-YYYY-MM-DD`.

Загрузка модели на стенд и перезапуск `api` одной командой (от пользователя `deploy` на сервере):

```bash
cd /opt/yandex-games-recommender
docker compose pull
./fetch-artifacts.sh                  # последний релиз
./fetch-artifacts.sh model-YYYY-MM-DD # конкретный релиз
docker compose up -d
```

Скрипт скачивает архив, сверяет `.sha256` (при битом архиве старая модель остаётся), обновляет том `artifacts`, перезапускает `api` и выводит `/health` (`artifacts_version`, `built_at`, `ranker: true`, `sequence: true`).

## 4. Проверка работы и обложек

```bash
curl -fsS https://<DEMO_DOMAIN>/health
curl -sI https://<DEMO_DOMAIN>/ | grep -i referrer-policy
```

`Caddyfile` выставляет `Referrer-Policy: no-referrer`, поэтому запросы браузера к `avatars.mds.yandex.net` идут без заголовка `Referer`. Проверить доступность обложки с сервера:

```bash
curl -fsSI "https://avatars.mds.yandex.net/get-games/18762293/2a000001a230d8320fc8c76cb6cea2d4d29c/pjpg464x261" | head -n 5
```

## 5. Откат и логи

Откат на любой предыдущий образ из GHCR одной командой (тег `sha-<40-символьный-хэш>` из GitHub Actions / Packages):

```bash
cd /opt/yandex-games-recommender
TAG=sha-<commit> docker compose up -d
```

Просмотр логов:

```bash
docker compose logs -f --tail=100 api caddy
```

## 6. Бэкап и восстановление БД

Добавить в `crontab -e` пользователя `deploy` (каждые 6 часов, хранение 14 дней):

```cron
0 */6 * * * /opt/yandex-games-recommender/backup-db.sh >> /opt/yandex-games-recommender/backups/cron.log 2>&1
```

Восстановление из бэкапа (останавливаем `api`, подменяем файл в томе `db`, запускаем обратно):

```bash
cd /opt/yandex-games-recommender
BACKUP_FILE=backups/app-YYYYMMDD-HHMMSS.sqlite3.gz
DB_VOL="$(docker compose config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["volumes"]["db"]["name"])')"

docker compose stop api
gunzip -c "$BACKUP_FILE" > /tmp/restore.sqlite3
docker run --rm -v "${DB_VOL}:/data" -v /tmp/restore.sqlite3:/restore.sqlite3:ro alpine:3.21 \
  sh -c 'rm -f /data/app.sqlite3-wal /data/app.sqlite3-shm && cp /restore.sqlite3 /data/app.sqlite3 && chown 10001:10001 /data/app.sqlite3'
rm -f /tmp/restore.sqlite3
docker compose start api
```
