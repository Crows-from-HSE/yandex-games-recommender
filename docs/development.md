# Разработка

Как устроен код и как с ним работать:
- модуль рекомендаций: команды и Python API;
- фронтенд стенда и мок;
- окно игры;
- пересборка отчётов и ролика.

Запуск стенда — в [run.md](run.md), правила работы в репозитории — в [CONTRIBUTING.md](../CONTRIBUTING.md).

## Модуль рекомендаций

Пакет [`src/recommender`](../src/recommender) офлайн собирает векторы игр, а онлайн по ответам игрока выбирает следующую карточку. Почему он устроен именно так — [dataset.md](dataset.md), итоговая модель простым языком — [model.pdf](model.pdf).

```bash
uv sync
uv run python -m recommender build --ranker   # CSV скрапера из data/export/ → artifacts/ (~10 мин)
uv run python -m recommender build            # то же без реранкера (~10 с)
uv run python -m recommender evaluate         # персональная выдача против базовой (~4 мин)
uv run python -m recommender evaluate --ranker --reviews   # плюс реранкер и проверка на оценках (~25 мин)
uv run python -m recommender precision5       # Precision@5 по протоколу ТЗ (precision5.md)
uv run python -m recommender demo --genres race --liked 272081
```

Сборку итоговой модели с SASRec и её публикацию в GitHub Releases описывает [model-release.md](model-release.md).

### Python API

```python
from recommender import Recommender

# один раз при старте, дальше — только numpy
rec = Recommender.load("artifacts")

# жанры для первого экрана: [{"name": "race", "title": "Гоночные игры", "games": 629}, ...]
rec.onboarding_genres()

cards = rec.next(
    liked=[272081],  # app_id из ответов игрока
    disliked=[96247],
    genres=["race"],  # выбор на онбординге, можно пустой
    shown=[],  # всё, что игрок уже видел
    k=1,
    personal=True,  # False — базовая выдача тем же интерфейсом
)
cards[0].to_dict()  # app_id, title, description, genres, image, play_url, score, because, because_title
```

`because_title` — игра из «интересно», на которую карточка похожа: для подписи «Потому что вам понравилась …». Если сходство слабое, поле пустое.

Для боковой панели — карточка вместе с объяснением выбора и профиль, по схемам `Explanation`, `Profile` и `GameMap` из [контракта](openapi.yaml):

```python
card, explanation = rec.recommend(liked, disliked, genres, shown, personal=True)  # None — игры кончились
profile = rec.profile_view(liked, disliked, genres, shown, personal=True, include_vector=False)
points = rec.game_map()  # GET /api/map: [{app_id, x, y, z, genre}, ...]
```

`recommend` выбирает ту же карточку, что `next(k=1)`, и объясняет её из того же прохода. В объяснении:
- основание выбора;
- похожие понравившиеся игры;
- вклады реранкера;
- место до последнего ответа (`rank_change`).

### Что важно знать

- **Выдача двухэтапная.** Формула отбирает 300 кандидатов, реранкер LightGBM их упорядочивает. Если в `artifacts/` есть `ranker.txt`, реранкер включается сам; без него работает формула.
- **Версия артефактов.** После обновления модуля артефакты нужно пересобрать: `Recommender.load` проверяет их версию.
- **Порядок `shown` важен.** Выдача разнообразится по последним показанным карточкам (клоны и тот же разработчик подряд), а до первого «интересно» чередует выбранные жанры.
- **Доля девушек среди игроков.** Если в `data/export/` лежит `player_gender.csv` (`cd scraper && python -m yagames.gender ...`), сборка добавляет этот признак. Без файла признак пропускается.

## API стенда

FastAPI-приложение — [`src/recommender/api`](../src/recommender/api). Контракт [openapi.yaml](openapi.yaml) — единый источник правды для бэкенда и фронтенда. Посмотреть его можно:
- в Swagger UI запущенного API (`/docs`);
- в [editor.swagger.io](https://editor.swagger.io);
- командой `npx @redocly/cli preview-docs docs/openapi.yaml`.

Тесты проверяют каждый ответ API по схемам контракта.

Административные команды:

```bash
uv run python -m recommender.api export --out results.csv     # результаты игр
uv run python -m recommender.api journal --out journal.csv    # журнал всех сессий
uv run python -m recommender.api backup --out app.sqlite3     # копия базы
uv run python -m recommender.api reset --yes                  # удалить все сессии
```

## Фронтенд

`frontend/` — React + TypeScript (Vite, bun), всё по контракту [openapi.yaml](openapi.yaml):
- онбординг по жанрам и смена жанров без сброса;
- лента «интересно / неинтересно» (клавиши ← →, свайп);
- окно игры с результатом «понравилась?»;
- понравившиеся и история с «почему показали»;
- журнал сессии;
- боковая панель: объяснение выбора, профиль, 3D-карта игр;
- переключатель «Наша модель / Популярное», режим для жюри (`?jury=1`), живой тест;
- «Сбросить» — полный сброс профиля.

```bash
cd frontend && bun install
bun run dev        # http://localhost:5173
bun run gen:api    # типы из docs/openapi.yaml — после каждого изменения контракта
bun run ci         # типы, линтер, тесты, сборка — как в CI
```

- **Без бэкенда работает мок.** Пока API не отвечает на `/health`, фронтенд в разработке отвечает сам себе: хранит сессию и отдаёт настоящие игры, обложки и карту из `src/api/mock/fixture.json`. Пересобрать эти данные — `uv run python scripts/mock_fixture.py`. В шапке тогда видна плашка «мок-данные», а тесты сверяют каждый ответ мока со схемами контракта.
- **С бэкендом.** Dev-сервер проксирует:
  - `/api` и `/health` — на `BACKEND_URL` (по умолчанию `http://127.0.0.1:8000`);
  - `/browser` — на окно игры (`GAME_BROWSER_URL`, по умолчанию `:8090`).

  Мок можно включить или выключить явно: `VITE_API_MOCK=on|off`.
- **Режим новых сессий** задаёт сервер (`SESSION_MODE`):
  - `personal` (по умолчанию) — наша модель;
  - `random` — живой тест 50/50 «наша модель против популярного»;
  - `base` — только популярное.

  Переключатель в меню «⋯» создаёт сессию с выбранным режимом. Такие сессии в живой тест не идут.

## Окно игры

Яндекс Игры не встраиваются в чужой сайт через iframe. Поэтому игра открывается в Chromium на нашем сервере, а картинка и ввод идут через WebSocket в `<canvas>` на странице стенда. Это обычная страница Яндекс Игр с рекламой, без входа в аккаунт и без кук игрока. Оценка «понравилась?» — наша логика поверх окна. Устройство, правила и протокол — [game-window.md](game-window.md).

## Отчёты и ролик

| Что | Команда |
|---|---|
| [model.pdf](model.pdf) | `uv run --with matplotlib --with reportlab python analysis/model_report.py` |
| [report.pdf](report.pdf), отчёт по датасету | `uv run --with matplotlib --with reportlab --with duckdb python analysis/report.py` (нужны CSV скрапера и результаты прогонов) |
| [adaptivity.pdf](adaptivity.pdf) | `uv run --with matplotlib --with reportlab python analysis/adaptivity_report.py` |
| [model-video.mp4](model-video.mp4) | `uv run --group browser --with edge-tts python analysis/model_video.py` (нужны ffmpeg и Chromium для Playwright) |
| Синтетический мир платформы | `uv run python -m recommender.synth.experiment` — [synthetic.md](synthetic.md) |
