# Запуск и окружение

Всё, что нужно, чтобы поднять стенд у себя: проверенные версии, команды, адреса и порты, переменные окружения, тестовые данные, сброс состояния и список внешних сервисов.

Готовый стенд: **https://153.51.181.128.sslip.io** — ставить ничего не нужно.

## Проверенное окружение

| Что | Версия |
|---|---|
| ОС, разработка и замеры | macOS 27.2.1, MacBook Air (Apple M5, 10 ядер, 16 ГБ) |
| ОС, демо-стенд | Ubuntu 26.04.1 LTS, 4 vCPU, 7,7 ГБ RAM, Docker 29.10, Compose v5.8 |
| Браузер | Chromium 156 (Playwright 1.64.1): автотесты, ручная проверка и окно игры на сервере. Другие современные браузеры не проверяли |
| Python | 3.12.16, менеджер [uv](https://docs.astral.sh/uv/) 0.13 |
| Бэкенд и модель | FastAPI 0.167, uvicorn 0.56, pydantic 2.14, numpy 2.5.5, scipy 1.18.1, scikit-learn 1.9.1, LightGBM 4.7.0 |
| Окно игры | Playwright 1.64.1, Chromium headless shell |
| Фронтенд | [bun](https://bun.sh) 1.4.4, TypeScript 6.0, React 19.3, Vite 8.4, Vitest 5.1 |

Точные версии всех зависимостей зафиксированы в `uv.lock` и `frontend/bun.lock`. Видеокарта не нужна: модель считается на numpy, torch на стенде не используется.

## Локально без Docker

Нужны: macOS или Linux, Python 3.12, uv, bun и curl. Если bun не установлен, вместо `bun` подойдёт `npx bun@1.4.4` (нужен Node.js).

```bash
git clone https://github.com/Crows-from-HSE/yandex-games-recommender.git
cd yandex-games-recommender

# один раз
scripts/model_release.sh fetch model-2026-12-12 artifacts    # модель, 42 МБ, проверка sha256
uv run --group browser playwright install chromium           # Chromium для окна игры, ~150 МБ
(cd frontend && bun install && bun run build)                # сборка фронтенда

# три процесса, каждый в своём терминале
uv run --group serve uvicorn recommender.api:app --port 8000          # API и модель
uv run --group browser uvicorn game_browser.server:app --port 8090    # окно игры
(cd frontend && bun x vite preview --port 4173)                       # стенд
```

Откройте **http://localhost:4173**. Сервер окна игры по умолчанию принимает подключения только со страниц `http://localhost:4173`, `http://localhost:5173` и `http://127.0.0.1:5173`. Поэтому preview открывайте именно на `localhost`, а другие адреса добавляйте в `BROWSER_ALLOWED_ORIGINS`.

После старта в `curl http://localhost:8000/health` должно быть `"games": 19548, "ranker": true, "sequence": true`.

Режим разработки с горячей перезагрузкой: `cd frontend && bun run dev`, стенд на http://localhost:5173. Пока API не отвечает, фронтенд работает на встроенном моке, и в шапке видна плашка «мок-данные».

## Локально в Docker (как на сервере)

Образы в GHCR приватные, поэтому собираем их из исходников. Сборка занимает несколько минут, образы весят 1,25 и 1,41 ГБ.

```bash
docker build -t ghcr.io/crows-from-hse/yandex-games-recommender:local .
docker build -f deploy/Dockerfile.browser -t ghcr.io/crows-from-hse/yandex-games-recommender-browser:local .

cd deploy
cp .env.example .env
# в .env: DEMO_DOMAIN=localhost, DEMO_URL=https://localhost, TAG=local
./fetch-artifacts.sh model-2026-12-12    # модель в том artifacts, печатает /health
docker compose up -d
```

Стенд — **https://localhost**. Caddy выпускает локальный сертификат, поэтому браузер один раз предупредит о нём. Деплой на сервер с автодеплоем описан в [deploy/README.md](../deploy/README.md).

## Адреса и порты

| Порт | Что | Когда |
|---|---|---|
| 4173 | стенд: собранный фронтенд, проксирует `/api`, `/health`, `/browser` | локально, `vite preview` |
| 5173 | стенд в режиме разработки, те же прокси | локально, `bun run dev` |
| 8000 | API (FastAPI) и модель; Swagger UI — `/docs`, контракт — [openapi.yaml](openapi.yaml) | всегда |
| 8090 | сервер окна игры: WebSocket `/browser/ws` | всегда |
| 80, 443 | Caddy: HTTPS, `/browser/*` → окно игры, остальное → API | Docker |

## Переменные окружения

Без переменных всё работает со значениями по умолчанию.

**API** (`uvicorn recommender.api:app`)

| Переменная | По умолчанию | Что задаёт |
|---|---|---|
| `ARTIFACTS_DIR` | `artifacts` | папка с моделью |
| `DB_PATH` | `data/app.sqlite3` | файл SQLite с сессиями и журналом |
| `SESSION_MODE` | `personal` | режим новых сессий: `personal` — наша модель, `base` — популярное, `random` — живой тест 50/50 |
| `FRONTEND_DIST` | `frontend/dist` | собранный фронтенд, если API отдаёт его сам (так в Docker) |
| `CORS_ORIGINS`, `DEMO_URL` | — | разрешённые адреса фронтенда |
| `RATE_LIMIT_REQUESTS`, `RATE_LIMIT_WINDOW_SECONDS` | `120`, `60` | лимит запросов на одну сессию |

**Окно игры** (`uvicorn game_browser.server:app`)

| Переменная | По умолчанию | Что задаёт |
|---|---|---|
| `BROWSER_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173` | с каких страниц можно подключиться |
| `BROWSER_MAX_SESSIONS` | `3` | сколько игр открыто одновременно |
| `BROWSER_IDLE_SECONDS` | `600` | через сколько секунд без действий окно закрывается |
| `BROWSER_MAX_FPS`, `BROWSER_JPEG_QUALITY` | `25`, `60` | частота и качество картинки |
| `BROWSER_DIRECT_INTERFACE` | — | сетевой интерфейс в обход VPN (см. ниже) |
| `BROWSER_MEM_LIMIT` | `3g` | только Docker: лимит памяти контейнера |

**Фронтенд**

| Переменная | Что задаёт |
|---|---|
| `BACKEND_URL`, `GAME_BROWSER_URL` | куда dev- и preview-сервер проксируют API и окно игры (по умолчанию `127.0.0.1:8000` и `:8090`) |
| `VITE_API_MOCK` | `on` / `off` — включить или выключить мок явно |
| `VITE_COVER_PROXY=1` | при сборке: обложки через прокси `/covers` (нужно с VPN) |
| `DIRECT_INTERFACE` | интерфейс, через который прокси забирает обложки в обход VPN |

## Тестовые данные

- **Каталог стенда** — 19 548 игр Яндекс Игр в модели `model-2026-12-12` (GitHub Releases). Загружается командой `scripts/model_release.sh fetch` (или `deploy/fetch-artifacts.sh` в Docker). Сырые выгрузки скрапера в репозиторий не входят: модель уже собрана. Как пересобрать — [model-release.md](model-release.md).
- **Тестовый набор для Precision@5** — [data/precision5/testset.json](data/precision5/testset.json), явно помечен как тестовые данные. В нём:
  - каталог из 350 игр с полями `id`, `title`, `description`, `genres`, `url`;
  - 5 размеченных профилей;
  - разбиение на обратную связь и проверку.

  Расчёт одной командой — [precision5.md](precision5.md).
- **Живые сессии** из отчёта об адаптивности — [data/adaptivity_sessions.json](data/adaptivity_sessions.json).

## Сброс состояния

| Что сбросить | Как |
|---|---|
| Один профиль | кнопка «Сбросить» в шапке стенда (`DELETE /api/sessions/{id}`): сессия удаляется со всеми ответами, результатами и журналом |
| Все сессии | `uv run python -m recommender.api reset --yes`, в Docker — `docker compose exec api python -m recommender.api reset --yes` |
| Совсем всё | остановить API и удалить файл `DB_PATH` (Docker: `docker compose down -v` удалит и модель) |

Выгрузки для анализа (те же команды, что и `reset`):
- `export --out results.csv` — результаты игр;
- `journal --out journal.csv` — журнал показов, ответов, переходов и смен жанров;
- `backup --out app.sqlite3` — копия базы.

## Внешние сервисы и загрузки

Платных API нет, ключи и аккаунты не нужны.

| Сервис | Зачем | Когда |
|---|---|---|
| Яндекс Игры (`yandex.ru/games`) | страница игры открывается в окне стенда (Chromium на нашем сервере) или по ссылке. Без входа в аккаунт и без кук игрока | при игре |
| `avatars.mds.yandex.net` | обложки игр, браузер игрока грузит их напрямую | всегда |
| GitHub Releases | архив модели, 42 МБ | один раз |
| CDN Playwright | Chromium для окна игры, ~150 МБ | один раз |
| PyPI, npm | зависимости | при установке |
| GHCR | образы стенда для автодеплоя | только сервер |
| Edge TTS | озвучка ролика `docs/model-video.mp4` при пересборке (`analysis/model_video.py`) | стенду не нужен |

Каталог и истории игроков для обучения собраны скрапером ([scraper/](../scraper/README.md)) с публичных страниц Яндекс Игр.

## VPN в режиме TUN

Если на машине включён VPN, который перехватывает весь трафик, TLS-соединения с серверами Яндекса могут рваться. Обход — ходить к Яндексу мимо VPN через основной интерфейс (`en0` на macOS):

```bash
BROWSER_DIRECT_INTERFACE=en0 uv run --group browser uvicorn game_browser.server:app --port 8090
cd frontend && VITE_COVER_PROXY=1 bun run build && DIRECT_INTERFACE=en0 bun x vite preview --port 4173
```

## Проверки

```bash
uv run pytest -q                  # модель, API по контракту, Precision@5
uv run ruff check src tests
cd frontend && bun run ci         # типы из контракта, линтер, тесты, сборка
```

То же запускает CI на каждый PR.
