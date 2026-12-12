# Модель: сборка и выкладка

В образе стенда нет ни данных, ни модели:
- данные скрапера большие и содержат ники игроков, в публичном реестре им не место;
- модель собирается из данных и выкладывается архивом в GitHub Release.

Стенд скачивает архив и читает его из `ARTIFACTS_DIR`. Новая модель выкатывается без пересборки образа.

## Что в артефактах

| Файл | Что это |
|---|---|
| `games.json` | каталог: название, описание, жанры, обложка, ссылка, рейтинг |
| `vectors.npy` | векторы игр: описание, жанры, теги и истории игроков |
| `popularity.npy` | популярность игр |
| `ranker.txt` | реранкер LightGBM |
| `sasrec.npz` | SASRec, «что играют после этого» |
| `map.npz` | карта игр для панели |
| `keywords.npz` | словарь «слов вкуса» |
| `meta.json` | версия артефактов, дата сборки, жанры |

Ников и историй игроков в артефактах нет. Это проверяет `tests/test_artifacts_privacy.py`.

Архив весит около 40 МБ. API с моделью занимает около 0,5 ГБ памяти (замер в контейнере — 520 МиБ после карты и профиля), карточка считается за 15 мс (`docs/dataset.md`).

## Собрать

Нужны CSV скрапера в `data/export/`.

```bash
# 1. SASRec, если менялся каталог или игроки (нужен torch: uv sync --group embed; долго)
uv run python -m recommender sequence --out data/eval/cache/sasrec.npz

# 2. Векторы, карта, словарь и реранкер (~17 мин на ноутбуке)
uv run python -m recommender build --out data/release/model --ranker --sequence data/eval/cache/sasrec.npz
```

`build` сам проверяет, что SASRec обучен на том же каталоге. Проверить модель локально:

```bash
uv run python -m recommender demo --artifacts data/release/model --genres race --liked 272081
ARTIFACTS_DIR=data/release/model uv run --group serve uvicorn recommender.api:app --port 8000
curl -s localhost:8000/health   # artifacts_version 6, built_at — дата сборки, ranker и sequence — true
```

## Выложить

```bash
scripts/model_release.sh publish data/release/model
```

Скрипт упаковывает папку в `model-ГГГГ-ММ-ДД.tar.gz`, считает sha256 и создаёт релиз `model-ГГГГ-ММ-ДД` с этими файлами. Если релиз с таким тегом уже есть, файлы заменяются. Нужен `gh`, залогиненный в организацию.

## Забрать на стенд

**Стенд в Docker** (`deploy/`, задача #39): `deploy/fetch-artifacts.sh model-ГГГГ-ММ-ДД`. Скрипт:
- скачивает архив релиза в том `artifacts`;
- перезапускает `api`;
- печатает `/health`.

**Локальный запуск** (на ноутбуке, например на защите):

```bash
scripts/model_release.sh fetch model-2026-12-12 artifacts
uv run --group serve uvicorn recommender.api:app --port 8000
```

`fetch` работает без `gh`, нужен только `curl`. Он:
- скачивает архив и проверяет sha256;
- распаковывает его рядом;
- подменяет папку целиком. При битом архиве старая модель остаётся.

После перезапуска API в `/health` должна быть дата сборки новой модели (`model.built_at`) и `ranker: true, sequence: true`.

Сессии игроков лежат в SQLite (`DB_PATH`) и смену модели переживают. Если у новой модели другой каталог, игры, которых в нём нет, просто не попадут в профиль.
