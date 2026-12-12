# yandex-games-recommender

**«Во что сыграть дальше?»** — сервис, который показывает по одной игре и учится на ответах игрока.

Трек 3 «Вовлечение и возвращение». Условия — [docs/hackathon.md](docs/hackathon.md).

## Как это работает
1. **Первый вход.** Игрок выбирает любимые жанры или пропускает этот шаг.
2. **Карточка игры:** название, описание, жанры, изображение (если есть) и кнопка «Играть», которая открывает игру по ссылке.
3. **Ответ:** «Интересно» или «Неинтересно» кнопками, свайп как дополнительный способ ввода. Сервис пересчитывает порядок следующих игр.
4. **Список «Интересно».** Отмеченные игры сохраняются отдельно.

## ML
- **Представление игр** по описаниям и жанрам.
- **Профиль интересов** обновляется по каждому ответу игрока.
- **Ранжирование** ещё не просмотренных игр по профилю.
- **Сравнение с базовой выдачей:** показываем, чем персональная выдача лучше простой.

## Модуль рекомендаций
Пакет [`src/recommender`](src/recommender): офлайн собирает векторы игр, онлайн по ответам игрока выбирает следующую карточку. Как и почему он устроен — [docs/dataset.md](docs/dataset.md). Итоговая модель простым языком, с графиками — [docs/model.pdf](docs/model.pdf) (сборка: `uv run --with matplotlib --with reportlab python analysis/model_report.py`).

Ролик на две минуты о том, как модель выбирает следующую игру, — [docs/model-video.mp4](docs/model-video.mp4). Карта игр, кандидаты, места до и после ответа и вклад признаков в нём взяты из релизной модели. Сборка: `uv run --group browser --with edge-tts python analysis/model_video.py` (нужны ffmpeg и Chromium для Playwright).

Контракт API демо-стенда (сессии, карточки, результаты игр, профиль и объяснения для боковой панели) — [docs/openapi.yaml](docs/openapi.yaml); посмотреть — в [editor.swagger.io](https://editor.swagger.io) или `npx @redocly/cli preview-docs docs/openapi.yaml`, мок-сервер для фронтенда — `npx @stoplight/prism-cli mock docs/openapi.yaml`.

```bash
uv sync
uv run python -m recommender build --ranker   # CSV скрапера из data/export/ → artifacts/ (~10 мин)
uv run python -m recommender build            # то же без реранкера (~10 с)
uv run python -m recommender evaluate         # персональная выдача против базовой (~4 мин)
uv run python -m recommender evaluate --ranker --reviews   # плюс реранкер и проверка на оценках (~25 мин)
uv run python -m recommender demo --genres race --liked 272081
```

В бэкенде:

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

Для боковой панели (#43) — карточка вместе с объяснением выбора и профиль, по схемам `Explanation`, `Profile` и `GameMap` из контракта:

```python
card, explanation = rec.recommend(liked, disliked, genres, shown, personal=True)  # None — игры кончились
profile = rec.profile_view(liked, disliked, genres, shown, personal=True, include_vector=False)
points = rec.game_map()  # GET /api/map: [{app_id, x, y, genre}, ...]
```

`recommend` выбирает ту же карточку, что `next(k=1)`, и объясняет её из того же прохода. В объяснении:
- основание выбора;
- похожие понравившиеся игры;
- вклады реранкера;
- место до последнего ответа (`rank_change`).

Карточка с объяснением и профилем считается за 15 мс. Готовая модель для стенда лежит в GitHub Releases (`model-ГГГГ-ММ-ДД`); как собрать, выложить и забрать её — [docs/model-release.md](docs/model-release.md).

Если в `data/export/` лежит `player_gender.csv` (`cd scraper && python -m yagames.gender ...`), сборка добавляет признак «доля девушек среди игроков игры», без него — пропуск.

Выдача двухэтапная: формула отбирает 300 кандидатов, обученный реранкер (LightGBM) их упорядочивает. Если в `artifacts/` есть `ranker.txt`, реранкер включается сам; без него работает формула. После обновления модуля артефакты нужно пересобрать: `Recommender.load` проверяет их версию.

Порядок `shown` важен: выдача разнообразится по последним показанным карточкам (клоны и тот же разработчик подряд), а до первого «интересно» чередует выбранные жанры.

Готовы скрапер ([scraper/](scraper/README.md)), модуль рекомендаций, окно игры и фронтенд стенда (пока на моке); бэкенд и деплой — в работе. Как мы работаем — [CONTRIBUTING.md](CONTRIBUTING.md).

## Окно игры
Яндекс Игры не встраиваются в чужой сайт через iframe, поэтому игра открывается в Chromium на нашем сервере, а картинка и ввод идут через WebSocket в `<canvas>` на странице стенда. Это обычная страница Яндекс Игр с рекламой, без входа в аккаунт и без кук игрока. Оценка «понравилась?» — наша логика поверх окна. Как устроено, правила, протокол — [docs/game-window.md](docs/game-window.md).

```bash
uv run --group browser playwright install chromium          # один раз
uv run --group browser uvicorn game_browser.server:app --port 8090
cd frontend && bun install && bun run dev                   # http://localhost:5173
```

С VPN в режиме TUN добавьте `BROWSER_DIRECT_INTERFACE=en0`: тогда Chromium окна ходит к Яндексу мимо VPN.

## Фронтенд стенда
`frontend/` — React + TypeScript (Vite, bun), всё по контракту [docs/openapi.yaml](docs/openapi.yaml):
- онбординг по жанрам;
- лента «интересно / неинтересно» (клавиши ← →, свайп);
- окно игры с результатом «понравилась?»;
- понравившиеся и история с «почему показали»;
- боковая панель: объяснение выбора, профиль в векторах, 3D-карта игр с поворотом;
- переключатель «Наша модель / Популярное», режим для жюри (`?jury=1`), живой тест;
- «Сбросить» — полный сброс профиля: сессия удаляется на сервере со всеми ответами и результатами, вклад в живой тест пропадает (`DELETE /api/sessions/{id}`).

Обнулить весь живой тест (например, после проверок): `uv run python -m recommender.api reset --yes`.

**Режим новых сессий** задаёт сервер (`SESSION_MODE`). По умолчанию `personal` — наша модель: жюри проверяет, что выдача меняется от ответов. `random` включает живой тест 50/50 «наша модель против популярного», `base` — только популярное. Переключатель в меню «⋯» создаёт сессию с выбранным режимом.

**Итоговая версия локально, с VPN.** Продакшен-сборка с обложками через прокси мимо VPN:

```bash
cd frontend && VITE_COVER_PROXY=1 bun run build && DIRECT_INTERFACE=en0 bun x vite preview   # http://localhost:4173
```

```bash
cd frontend && bun install
bun run dev        # http://localhost:5173
bun run gen:api    # типы из docs/openapi.yaml — после каждого изменения контракта
bun run ci         # типы, линтер, тесты, сборка — как в CI
```

**Без бэкенда работает мок.** Пока бэкенд (#36) не отвечает на `/health`, фронтенд в разработке отвечает сам себе: сохраняет сессию и отдаёт настоящие игры, обложки и карту из `src/api/mock/fixture.json`. Пересобрать данные: `uv run python scripts/mock_fixture.py`. В шапке тогда видна плашка «мок-данные». Каждый ответ мока тесты сверяют со схемами контракта.

**С бэкендом.** Dev-сервер проксирует `/api` и `/health` на `BACKEND_URL` (по умолчанию `http://127.0.0.1:8000`), `/browser` — на окно игры (`GAME_BROWSER_URL`, по умолчанию `:8090`). Мок можно включить или выключить явно: `VITE_API_MOCK=on|off`.

**С VPN в режиме TUN** обложки с `avatars.mds.yandex.net` могут не грузиться. Тогда запускайте `DIRECT_INTERFACE=en0 bun run dev`: dev-сервер будет забирать их мимо VPN.

## Синтетические данные платформы
Что даст адаптивной выдаче датасет, который Яндекс Игры могут собрать сами (показы, исход игры, телеметрия, причины отказа, случайный трафик): синтетический мир, откалиброванный по реальным данным, — [docs/synthetic.md](docs/synthetic.md). Пакет `recommender.synth`, запуск — `uv run python -m recommender.synth.experiment`.

## Лицензия
[MIT](LICENSE)
