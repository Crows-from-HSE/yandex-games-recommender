# Во что сыграть дальше?

🎬 **[Видео: как модель выбирает следующую игру, 2 минуты](docs/model-video.mp4)**

Сервис показывает по одной игре из каталога Яндекс Игр и после каждого ответа «интересно / неинтересно» пересчитывает, что показать дальше. Хакатон, трек 3 «Вовлечение и возвращение».

**Демо-стенд:** https://153.51.181.128.sslip.io

## Запуск локально

Нужны macOS или Linux, Python 3.12, [uv](https://docs.astral.sh/uv/), [bun](https://bun.sh) 1.4 и curl. Проверено на macOS 27.2 и Ubuntu 26.04 в Chromium 156.

```bash
scripts/model_release.sh fetch model-2026-12-12 artifacts    # модель, 42 МБ
uv run --group browser playwright install chromium           # Chromium для окна игры
(cd frontend && bun install && bun run build)

uv run --group serve uvicorn recommender.api:app --port 8000          # API и модель
uv run --group browser uvicorn game_browser.server:app --port 8090    # окно игры
(cd frontend && bun x vite preview --port 4173)                       # стенд: http://localhost:4173
```

Сбросить профиль можно кнопкой «Сбросить» на стенде, все сессии — командой `uv run python -m recommender.api reset --yes`.

Docker, порты, переменные окружения, тестовые данные, внешние сервисы и VPN — в [docs/run.md](docs/run.md).

## Документация

| Документ | О чём |
|---|---|
| [docs/run.md](docs/run.md) | запуск: проверенные версии, команды, порты, переменные, тестовые данные, сброс, внешние сервисы |
| [docs/check-scenario.md](docs/check-scenario.md) | сценарий проверки: три чистых профиля, действия и ожидаемые результаты, пример «поднялась после ответа» |
| [docs/architecture.md](docs/architecture.md) | архитектура, ограничения, замеры качества, скорости и памяти |
| [docs/precision5.md](docs/precision5.md) | Precision@5 по протоколу ТЗ: размеченные профили, одна команда |
| [docs/demo.md](docs/demo.md) | сценарий демо на 4 минуты, сбой и восстановление |
| [docs/hackathon.md](docs/hackathon.md) | задание трека и где выполнено каждое требование |
| [docs/analytics.pdf](docs/analytics.pdf) | вся аналитика одним файлом: сигналы игроков и их связи, 16 гипотез с проверкой, на чём училась модель |
| [docs/pitch/](docs/pitch/README.md) | презентация на защиту, план выступления и графики |
| [docs/model.pdf](docs/model.pdf) | итоговая модель простым языком, с графиками и метриками |
| [docs/adaptivity.pdf](docs/adaptivity.pdf) | 15 живых сессий на стенде: как выдача подстраивается |
| [docs/openapi.yaml](docs/openapi.yaml) | контракт API (Swagger UI — `http://localhost:8000/docs`) |
| [docs/game-window.md](docs/game-window.md) | окно Яндекс Игр внутри стенда: почему не iframe и как соблюдаем правила |
| [docs/development.md](docs/development.md) | разработка: команды и Python API модели, фронтенд и мок, пересборка отчётов |
| [docs/dataset.md](docs/dataset.md) | данные и эксперименты, из которых выросла модель |
| [docs/model-release.md](docs/model-release.md) | сборка и выкладка модели |
| [deploy/README.md](deploy/README.md) | деплой на сервер: Docker, Caddy, автодеплой, бэкапы |
| [docs/synthetic.md](docs/synthetic.md) | какой датасет стоит собирать платформе |
| [scraper/README.md](scraper/README.md) | сбор публичных данных Яндекс Игр |
| [CONTRIBUTING.md](CONTRIBUTING.md) | как мы работаем |

## Лицензия

[MIT](LICENSE)
