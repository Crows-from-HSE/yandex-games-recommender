# Документы yandex-games-recommender

**Для сдачи и проверки**
- [run.md](run.md) — запуск: проверенные версии, команды, порты, переменные окружения, тестовые данные, сброс, внешние сервисы
- [check-scenario.md](check-scenario.md) — сценарий проверки: три чистых профиля, действия и ожидаемые результаты
- [architecture.md](architecture.md) — архитектура, ограничения, замеры
- [precision5.md](precision5.md) — Precision@5 по протоколу ТЗ
- [demo.md](demo.md) — сценарий демо на 4 минуты, сбой и восстановление; QR-код стенда — [stand-qr.png](stand-qr.png)
- [hackathon.md](hackathon.md) — задание трека и где выполнено каждое требование

**Модель**
- [analytics.pdf](analytics.pdf) — вся аналитика одним файлом: сигналы игроков и их связи, 16 гипотез с проверкой, обучение модели
- [pitch/](pitch/README.md) — презентация на защиту, план и графики
- [model.pdf](model.pdf) — итоговая модель простым языком, с графиками
- [model-video.mp4](model-video.mp4) — ролик на 2 минуты: как модель выбирает следующую игру
- [adaptivity.pdf](adaptivity.pdf) — 15 живых сессий на стенде
- [dataset.md](dataset.md) — что собрал скрапер, эксперименты и выводы для модели
- [report.pdf](report.pdf) — отчёт с графиками по датасету
- [synthetic.md](synthetic.md) — какой датасет стоит собирать платформе
- [model-release.md](model-release.md) — сборка и выкладка модели

**Стенд**
- [openapi.yaml](openapi.yaml) — контракт API
- [game-window.md](game-window.md) — окно Яндекс Игр внутри стенда
- [development.md](development.md) — разработка: модуль, API, фронтенд, отчёты
- [../deploy/README.md](../deploy/README.md) — деплой на сервер
