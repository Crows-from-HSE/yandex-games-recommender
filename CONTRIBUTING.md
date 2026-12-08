# Как мы работаем

Правила для команды на хакатоне. Они короткие, чтобы не тормозить, и строгие там, где ошибка стоит баллов.

## Коротко
1. Взял задачу на доске → назначил себя → статус **In Progress**.
2. Ветка от `master`: `feat/7-ranker`.
3. Коммиты маленькие, сообщения по [Conventional Commits](#коммиты).
4. PR в `master` с заголовком `feat(ml): ранжирование по профилю интересов` и строкой `Closes #7`.
5. Ждёшь зелёный CI и approve от [@Artem-Kornilov-pro](https://github.com/Artem-Kornilov-pro).
6. Squash merge, ветка удаляется автоматически.

```mermaid
flowchart LR
    I["Issue"] --> B["Ветка<br/>feat/7-…"] --> P["Pull Request"]
    P --> CI{"CI<br/>ci-ok + pr-rules"}
    CI -->|красный| B
    CI -->|зелёный| R{"Ревью<br/>@Artem-Kornilov-pro"}
    R -->|правки| B
    R -->|approve| M["Squash merge<br/>в master"]
    M --> CD["CD: образ в GHCR<br/>→ демо-стенд"]
```

## Правила хакатона, которые стоят баллов
Сроки уточняем по регламенту и вписываем сюда: окно для коммитов, code freeze, время сдачи. Условия трека — [docs/hackathon.md](docs/hackathon.md).

- Если коммиты разрешены только в окне хакатона — до старта ничего не коммитим, даже локально: дата коммита остаётся в истории.
- После code freeze в `master` попадают только `docs/` и `hotfix/`.
- Коммитим часто и осмысленно: история коммитов — часть оценки.

## Ветки
Формат: `<префикс>/<номер-issue>-<коротко-латиницей>`. Номер issue желателен, но не обязателен.

Пример: `feat/9-swipe-input`, `fix/duplicate-cards`.

| Префикс | Когда использовать | Пример |
| --- | --- | --- |
| `feat/`, `feature/` | новая функциональность | `feat/8-favorites-list` |
| `fix/`, `bugfix/` | исправление бага | `fix/21-empty-feed` |
| `hotfix/` | срочный фикс сломанного `master` перед демо | `hotfix/api-crash-on-start` |
| `core/` | каркас, общие модули, архитектура | `core/2-project-skeleton` |
| `docs/` | документация, README, презентация | `docs/18-readme` |
| `refactor/` | рефакторинг без изменения поведения | `refactor/feed-service` |
| `test/` | тесты | `test/profile-update` |
| `ci/` | GitHub Actions, CI/CD, деплой | `ci/16-deploy` |
| `build/` | зависимости, Docker, сборка | `build/dockerfile` |
| `chore/` | рутина: конфиги, мелкие правки | `chore/gitignore` |
| `perf/` | производительность | `perf/embeddings-cache` |
| `style/` | форматирование без изменения логики | `style/ruff-format` |
| `release/` | подготовка к сдаче | `release/final` |
| `spike/`, `exp/` | эксперимент, может не попасть в `master` | `exp/tfidf-vs-embeddings` |

Имя ветки проверяет CI (`pr-rules`): только латиница в нижнем регистре, цифры, `-`, `_`, `.`, `/`.

## Коммиты
Формат [Conventional Commits](https://www.conventionalcommits.org/ru/v1.0.0/):

```text
<тип>(<область>): <что сделано>
```

- **Типы:** `feat`, `fix`, `hotfix`, `core`, `docs`, `refactor`, `test`, `ci`, `build`, `chore`, `perf`, `style`, `revert`.
- **Области** (по желанию): `data`, `ml`, `eval`, `api`, `web`, `infra`, `docs`, `pitch`.
- Описание — по-русски или по-английски, в повелительном или прошедшем времени, без точки в конце.

```text
feat(ml): эмбеддинги игр по описаниям и жанрам
fix(web): свайп срабатывал дважды
docs: схема ранжирования в architecture.md
```

## Pull Request
- **Заголовок PR = сообщение коммита в `master`** (мержим через squash), поэтому он в том же формате. Его проверяет CI.
- В описании: что сделано, `Closes #N`, как проверить. Шаблон подставится сам.
- Маленькие PR мержатся быстрее. Больше ~400 строк — режь на части.
- Открывай **Draft PR** рано: видно, кто над чем работает, CI гоняется сразу.
- Включай auto-merge: `gh pr merge --auto --squash`. PR смержится сам, когда будут зелёный CI и approve.

## Защита `master`
| Правило | Кого касается |
| --- | --- |
| Прямой push, force push и удаление `master` запрещены | всех, включая админов |
| Merge только через PR с зелёными проверками `ci-ok` и `pr-rules` | всех, включая админов |
| Нужен approve от [@Artem-Kornilov-pro](https://github.com/Artem-Kornilov-pro) (см. [CODEOWNERS](.github/CODEOWNERS)) | всех, кроме лида: свои PR лид мержит сам, но только через PR и с зелёным CI |
| Новый push после approve сбрасывает approve | всех |

Нужно ревью — пингуй в чате команды со ссылкой на PR.

## CI/CD
| Workflow | Когда запускается | Что делает |
| --- | --- | --- |
| [CI](.github/workflows/ci.yml) | каждый PR и push в `master` | поиск секретов (gitleaks); если есть `pyproject.toml` — `ruff check`, `ruff format --check`, `pytest`; если есть `frontend/package.json` — `bun run ci`; если есть `scraper/requirements.txt` — ruff и тесты скрапера; если есть `Dockerfile` — сборка образа. Итог — проверка `ci-ok` |
| [PR rules](.github/workflows/pr-rules.yml) | открытие и правка PR | имя ветки и заголовок PR. Итог — проверка `pr-rules` |
| [CD](.github/workflows/cd.yml) | push в `master` (то есть после merge) | образ в `ghcr.io/crows-from-hse/yandex-games-recommender`; если настроен стенд — деплой по SSH |

Перед push прогоняй то же, что CI:

```bash
uv run ruff check . && uv run ruff format --check . && uv run pytest
```

## Код
- Python 3.12, зависимости через `uv`. `uv.lock` коммитим.
- Стиль — `ruff`, форматирование — `ruff format`. Не спорим о стиле, спорим о логике.
- Фронтенд — в `frontend/`, Bun; скрипт `ci` в `package.json` проверяет и собирает.
- Изменение представлений, профиля или ранжирования — с цифрами в PR: персональная выдача против базовой на одном и том же офлайн-сценарии.
- Большие данные и веса моделей в git не кладём: `data/` и `artifacts/` в `.gitignore`, в репо — скрипт, который их получает.

## Секреты
- **Никаких токенов, ключей и `.env` в git.** CI ищет секреты и упадёт, GitHub тоже блокирует push с секретами.
- Секреты лежат в `.env` локально (шаблон — `.env.example`) и в GitHub Secrets для CD.
- Если секрет утёк (в коммит, в чат, на скриншот) — **сразу перевыпусти токен** и напиши в чат команды. Удаления коммита недостаточно.
- Не логируем токены и персональные данные игроков.

## Доска задач
Задачи живут в [GitHub Issues](https://github.com/Crows-from-HSE/yandex-games-recommender/issues) и на доске GitHub Project организации.

- **Метки:** тип (`feat`, `fix`, `core`, `docs`, `ci`…), область (`area:data`, `area:ml`, `area:eval`, `area:api`, `area:web`, `area:infra`, `area:pitch`), приоритет (`P0`, `P1`, `P2`), `blocked`.
- **Поля проекта:** «Слот» — к какому времени задача должна быть готова, «Оценка (ч)».
- Застрял больше чем на 30 минут — ставь `blocked` и пиши в чат.

## Задача готова, когда
- [ ] PR смержен в `master`, CI зелёный.
- [ ] Выполнены пункты «Готово, когда» из issue.
- [ ] Если поменялось поведение — обновлены README или `docs/`.
- [ ] Issue закрыт (через `Closes #N` закрывается сам).
