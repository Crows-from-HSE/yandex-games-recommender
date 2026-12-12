"""Тесты FastAPI-бэкенда демо-стенда и сверка ответов с docs/openapi.yaml."""

from __future__ import annotations

import csv
import secrets
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from recommender.api import Database, Settings, create_app
from recommender.api import db as db_module
from recommender.api.__main__ import main as api_cli_main
from recommender.api.db import AnswerRecord, ResultRecord, effective_signals

OPENAPI_PATH = Path(__file__).resolve().parents[1] / "docs" / "openapi.yaml"


@pytest.fixture(scope="session")
def openapi_spec() -> dict:
    return yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def validate_response(openapi_spec: dict):
    """Проверка JSON-ответа по схеме из docs/openapi.yaml для (path, method, status)."""
    root_uri = "urn:yandex-games-recommender:openapi"
    registry = Registry().with_resource(
        root_uri,
        Resource.from_contents(openapi_spec, default_specification=DRAFT202012),
    )

    def _validate(path: str, method: str, status: int, body: object) -> None:
        resp_spec = openapi_spec["paths"][path][method.lower()]["responses"][str(status)]
        if "$ref" in resp_spec:
            ref_name = resp_spec["$ref"].split("/")[-1]
            pointer = f"#/components/responses/{ref_name}/content/application~1json/schema"
        else:
            escaped_path = path.replace("~", "~0").replace("/", "~1")
            pointer = f"#/paths/{escaped_path}/{method.lower()}/responses/{status}/content/application~1json/schema"
        validator = Draft202012Validator({"$ref": f"{root_uri}{pointer}"}, registry=registry)
        errors = sorted(validator.iter_errors(body), key=lambda e: list(e.path))
        assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)

    return _validate


@pytest.fixture()
def api_client(rec, tmp_path: Path):
    settings = Settings(
        artifacts_dir=tmp_path / "artifacts",
        db_path=tmp_path / "app.sqlite3",
        frontend_dist=tmp_path / "no-dist",
    )
    with TestClient(create_app(settings, recommender=rec)) as client:
        yield client


def test_health_and_catalog_match_openapi(api_client, rec, validate_response):
    r = api_client.get("/health")
    assert r.status_code == 200
    body = r.json()
    validate_response("/health", "get", 200, body)
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["model"]["games"] == len(rec.games)
    assert body["model"]["ranker"] is False
    assert body["model"]["sequence"] is False

    r = api_client.get("/api/genres")
    assert r.status_code == 200
    genres = r.json()
    validate_response("/api/genres", "get", 200, genres)
    assert genres == rec.onboarding_genres()

    sample_id = rec.games[0]["app_id"]
    r = api_client.get(f"/api/games/{sample_id}")
    assert r.status_code == 200
    validate_response("/api/games/{app_id}", "get", 200, r.json())
    assert r.json()["app_id"] == sample_id

    r = api_client.get("/api/games/99999999")
    assert r.status_code == 404
    validate_response("/api/games/{app_id}", "get", 404, r.json())
    assert r.json()["code"] == "not_found"


def test_create_session_modes_and_validation(api_client, validate_response):
    r = api_client.post("/api/sessions", json={"genres": ["race", "race"], "mode": "personal"})
    assert r.status_code == 201
    s = r.json()
    validate_response("/api/sessions", "post", 201, s)
    assert s["mode"] == "personal"
    assert s["manual_mode"] is True
    assert s["genres"] == ["race"]

    r = api_client.post("/api/sessions", json={})
    assert r.status_code == 201
    s_auto = r.json()
    validate_response("/api/sessions", "post", 201, s_auto)
    assert s_auto["manual_mode"] is False
    assert s_auto["mode"] == "personal"  # по умолчанию — наша модель
    assert s_auto["genres"] == []

    for bad_payload in (
        {"genres": ["nonexistent_genre"]},
        {"genres": ["race"] * 11},
        {"mode": "random"},
    ):
        r = api_client.post("/api/sessions", json=bad_payload)
        assert r.status_code == 422
        validate_response("/api/sessions", "post", 422, r.json())


def test_session_mode_setting(rec, tmp_path: Path):
    """SESSION_MODE: random — живой тест 50/50, base — популярное; mode в запросе всегда главнее."""
    for setting, expected in (("random", {"personal", "base"}), ("base", {"base"})):
        settings = Settings(
            artifacts_dir=tmp_path / "artifacts",
            db_path=tmp_path / f"{setting}.sqlite3",
            frontend_dist=tmp_path / "x",
            session_mode=setting,
        )
        with TestClient(create_app(settings, recommender=rec)) as client:
            modes = {client.post("/api/sessions", json={}).json()["mode"] for _ in range(40)}
            assert modes == expected
            manual = client.post("/api/sessions", json={"mode": "personal"}).json()
            assert manual["mode"] == "personal" and manual["manual_mode"] is True


def test_session_mode_env_is_checked(monkeypatch):
    monkeypatch.setenv("SESSION_MODE", "Random")
    assert Settings.from_env().session_mode == "random"
    monkeypatch.setenv("SESSION_MODE", "half")
    with pytest.raises(ValueError):
        Settings.from_env()


def test_next_idempotent_without_answer_and_session_flow(api_client, validate_response):
    sid = api_client.post("/api/sessions", json={"genres": ["race"], "mode": "personal"}).json()["session_id"]

    first = api_client.post(f"/api/sessions/{sid}/next")
    assert first.status_code == 200
    card1 = first.json()
    validate_response("/api/sessions/{session_id}/next", "post", 200, card1)
    assert card1["exhausted"] is False
    assert card1["position"] == 1
    assert card1["explanation"]["app_id"] == card1["card"]["app_id"]
    assert card1["profile"]["stage"] == "genres"
    assert card1["profile"]["shown_count"] == 1

    again = api_client.post(f"/api/sessions/{sid}/next")
    assert again.status_code == 200
    assert again.json() == card1

    r_conflict = api_client.post(
        f"/api/sessions/{sid}/answers",
        json={"app_id": 99999999, "answer": "interesting"},
    )
    assert r_conflict.status_code == 409
    validate_response("/api/sessions/{session_id}/answers", "post", 409, r_conflict.json())
    assert r_conflict.json()["code"] == "not_shown"

    r_bool = api_client.post(
        f"/api/sessions/{sid}/answers",
        json={"app_id": True, "answer": "interesting"},
    )
    assert r_bool.status_code == 422
    validate_response("/api/sessions/{session_id}/answers", "post", 422, r_bool.json())

    ans1 = api_client.post(
        f"/api/sessions/{sid}/answers",
        json={"app_id": card1["card"]["app_id"], "answer": "interesting", "next": True},
    )
    assert ans1.status_code == 200
    ans1_body = ans1.json()
    validate_response("/api/sessions/{session_id}/answers", "post", 200, ans1_body)
    assert ans1_body["profile"]["stage"] == "personal"
    assert ans1_body["profile"]["liked_count"] == 1
    assert ans1_body["profile"]["disliked_count"] == 0
    assert ans1_body["next"]["position"] == 2
    assert ans1_body["next"]["card"]["app_id"] != card1["card"]["app_id"]

    ans1_flip = api_client.post(
        f"/api/sessions/{sid}/answers",
        json={"app_id": card1["card"]["app_id"], "answer": "not_interesting", "next": False},
    )
    assert ans1_flip.status_code == 200
    flip_body = ans1_flip.json()
    validate_response("/api/sessions/{session_id}/answers", "post", 200, flip_body)
    assert "next" not in flip_body
    assert flip_body["profile"]["liked_count"] == 0
    assert flip_body["profile"]["disliked_count"] == 1
    assert flip_body["profile"]["stage"] == "genres"

    state = api_client.get(f"/api/sessions/{sid}")
    assert state.status_code == 200
    state_body = state.json()
    validate_response("/api/sessions/{session_id}", "get", 200, state_body)
    assert len(state_body["shown"]) == 2
    assert state_body["shown"][0]["position"] == 1
    assert state_body["shown"][0]["answer"] == "not_interesting"
    assert state_body["shown"][0]["result"] is None
    assert state_body["shown"][1]["position"] == 2
    assert state_body["shown"][1]["answer"] is None
    assert state_body["liked"] == []


def test_session_persists_across_restart_and_exhausts_catalog(rec, tmp_path: Path, validate_response):
    db_path = tmp_path / "persist.sqlite3"
    settings = Settings(artifacts_dir=tmp_path / "artifacts", db_path=db_path, frontend_dist=tmp_path / "no-dist")

    with TestClient(create_app(settings, recommender=rec)) as client1:
        sid = client1.post("/api/sessions", json={"mode": "personal"}).json()["session_id"]
        seen: list[int] = []
        current = client1.post(f"/api/sessions/{sid}/next").json()
        for step in range(len(rec.games)):
            assert current["exhausted"] is False
            assert current["position"] == step + 1
            app_id = current["card"]["app_id"]
            assert app_id not in seen
            seen.append(app_id)
            answer = "interesting" if step % 3 == 0 else "not_interesting"
            res = client1.post(
                f"/api/sessions/{sid}/answers",
                json={"app_id": app_id, "answer": answer, "next": True},
            ).json()
            current = res["next"]
        assert current["exhausted"] is True
        assert "card" not in current
        validate_response("/api/sessions/{session_id}/next", "post", 200, current)
        assert len(seen) == len(rec.games)

    # После перезапуска сервера состояние и лайки восстанавливаются из SQLite
    with TestClient(create_app(settings, recommender=rec)) as client2:
        state = client2.get(f"/api/sessions/{sid}")
        assert state.status_code == 200
        body = state.json()
        validate_response("/api/sessions/{session_id}", "get", 200, body)
        assert len(body["shown"]) == len(rec.games)
        assert len(body["liked"]) == (len(rec.games) + 2) // 3


def test_unknown_session_and_bad_uuid_errors(api_client, validate_response):
    missing = str(uuid4())

    for method, path_tpl, path, payload in (
        ("get", "/api/sessions/{session_id}", f"/api/sessions/{missing}", None),
        ("post", "/api/sessions/{session_id}/next", f"/api/sessions/{missing}/next", None),
        (
            "post",
            "/api/sessions/{session_id}/answers",
            f"/api/sessions/{missing}/answers",
            {"app_id": 1000, "answer": "interesting"},
        ),
        (
            "post",
            "/api/sessions/{session_id}/results",
            f"/api/sessions/{missing}/results",
            {"app_id": 1000, "liked": True},
        ),
        ("get", "/api/sessions/{session_id}/results", f"/api/sessions/{missing}/results", None),
        ("get", "/api/sessions/{session_id}/profile", f"/api/sessions/{missing}/profile", None),
        (
            "get",
            "/api/sessions/{session_id}/explanations/latest",
            f"/api/sessions/{missing}/explanations/latest",
            None,
        ),
        (
            "get",
            "/api/sessions/{session_id}/explanations/{app_id}",
            f"/api/sessions/{missing}/explanations/1000",
            None,
        ),
    ):
        r = (
            getattr(api_client, method)(path, json=payload)
            if payload is not None
            else getattr(api_client, method)(path)
        )
        assert r.status_code == 404
        validate_response(path_tpl, method, 404, r.json())
        assert r.json()["code"] == "not_found"

    r_bad = api_client.get("/api/sessions/not-a-uuid")
    assert r_bad.status_code == 422
    assert r_bad.json()["code"] == "validation_error"


def test_effective_signals_result_overrides_answer():
    answers = [
        AnswerRecord(seq=1, app_id=100, answer="interesting", updated_at="2026-12-12T10:00:01.000000Z"),
        AnswerRecord(seq=2, app_id=200, answer="not_interesting", updated_at="2026-12-12T10:00:02.000000Z"),
        AnswerRecord(seq=3, app_id=300, answer="interesting", updated_at="2026-12-12T10:00:03.000000Z"),
    ]
    results = [
        ResultRecord(
            id=1,
            session_id="s1",
            app_id=100,
            liked=False,
            played_seconds=45,
            note=None,
            mode="personal",
            position=1,
            created_at="2026-12-12T10:01:00.000000Z",
            updated_at="2026-12-12T10:01:00.000000Z",
        ),
        ResultRecord(
            id=2,
            session_id="s1",
            app_id=200,
            liked=True,
            played_seconds=180,
            note=None,
            mode="personal",
            position=2,
            created_at="2026-12-12T10:02:00.000000Z",
            updated_at="2026-12-12T10:02:00.000000Z",
        ),
    ]
    liked, disliked = effective_signals(answers, results)
    assert liked == [300, 200]
    assert disliked == [100]


def test_utc_now_sorts_as_time(monkeypatch):
    """Строки времени сравниваются как текст — у всех должна быть одинаковая длина дробной части."""
    from datetime import UTC, datetime

    class Clock(datetime):
        moments = iter([datetime(2026, 12, 12, 10, 0, 1, 0, UTC), datetime(2026, 12, 12, 10, 0, 1, 500, UTC)])

        @classmethod
        def now(cls, tz=None):
            return next(cls.moments)

    monkeypatch.setattr(db_module, "datetime", Clock)
    earlier, later = db_module.utc_now(), db_module.utc_now()
    assert earlier == "2026-12-12T10:00:01.000000Z"
    assert sorted([later, earlier]) == [earlier, later]


def test_cors_and_static_frontend_serving(rec, tmp_path: Path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>demo-spa</body></html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

    settings = Settings(
        artifacts_dir=tmp_path / "artifacts",
        db_path=tmp_path / "app.sqlite3",
        frontend_dist=dist,
        cors_origins=("http://localhost:5173", "https://demo.example.org"),
    )
    with TestClient(create_app(settings, recommender=rec)) as client:
        # CORS разрешён только для стенда и localhost
        ok_cors = client.options(
            "/api/genres",
            headers={"Origin": "https://demo.example.org", "Access-Control-Request-Method": "GET"},
        )
        assert ok_cors.headers.get("access-control-allow-origin") == "https://demo.example.org"

        bad_cors = client.options(
            "/api/genres",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in bad_cors.headers

        # SPA и статика
        assert "demo-spa" in client.get("/").text
        assert "demo-spa" in client.get("/session/abc").text
        assert "console.log('ok')" in client.get("/assets/app.js").text

        # Несуществующий API-маршрут не падает на index.html, а отдаёт 404 Error
        api_404 = client.get("/api/does-not-exist")
        assert api_404.status_code == 404
        assert api_404.json()["code"] == "not_found"


def test_lifespan_loads_saved_artifacts(rec, tmp_path: Path):
    artifacts = tmp_path / "artifacts"
    rec.save(artifacts)
    settings = Settings(
        artifacts_dir=artifacts,
        db_path=tmp_path / "lifespan.sqlite3",
        frontend_dist=tmp_path / "no-dist",
    )
    with TestClient(create_app(settings)) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["model"]["games"] == len(rec.games)
        assert (tmp_path / "lifespan.sqlite3").is_file()


def test_database_wal_and_foreign_keys(tmp_path: Path):
    db = Database(tmp_path / "check.sqlite3")
    try:
        with db.read() as conn:
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        db.close()


def test_results_crud_override_and_validation(rec, tmp_path: Path, validate_response):
    db_path = tmp_path / "results.sqlite3"
    settings = Settings(artifacts_dir=tmp_path / "artifacts", db_path=db_path, frontend_dist=tmp_path / "no-dist")

    with TestClient(create_app(settings, recommender=rec)) as client:
        sid = client.post("/api/sessions", json={"genres": ["race"], "mode": "personal"}).json()["session_id"]
        card1 = client.post(f"/api/sessions/{sid}/next").json()
        app1 = card1["card"]["app_id"]

        # 409 для непоказанной игры
        r_missing = client.post(f"/api/sessions/{sid}/results", json={"app_id": 99999999, "liked": True})
        assert r_missing.status_code == 409
        validate_response("/api/sessions/{session_id}/results", "post", 409, r_missing.json())
        assert r_missing.json()["code"] == "not_shown"

        # 422 на неверные типы и границы
        for bad in (
            {"app_id": app1, "liked": True, "note": "x" * 501},
            {"app_id": app1, "liked": True, "played_seconds": -1},
            {"app_id": app1, "liked": True, "played_seconds": 86401},
            {"app_id": app1, "liked": "yes"},
            {"app_id": True, "liked": True},
            {"app_id": app1, "liked": True, "played_seconds": True},
        ):
            r_bad = client.post(f"/api/sessions/{sid}/results", json=bad)
            assert r_bad.status_code == 422
            validate_response("/api/sessions/{session_id}/results", "post", 422, r_bad.json())

        # Ответили на карточку «интересно», затем поиграли и отметили «не понравилось»
        ans1 = client.post(
            f"/api/sessions/{sid}/answers",
            json={"app_id": app1, "answer": "interesting", "next": True},
        ).json()
        app2 = ans1["next"]["card"]["app_id"]

        r_res1 = client.post(
            f"/api/sessions/{sid}/results",
            json={"app_id": app1, "liked": False, "played_seconds": 45, "note": "много рекламы"},
        )
        assert r_res1.status_code == 201
        body1 = r_res1.json()
        validate_response("/api/sessions/{session_id}/results", "post", 201, body1)
        assert body1["result"]["liked"] is False
        assert body1["result"]["position"] == 1
        assert body1["result"]["mode"] == "personal"
        assert body1["result"]["played_seconds"] == 45
        assert body1["result"]["note"] == "много рекламы"
        assert body1["profile"]["liked_count"] == 0
        assert body1["profile"]["disliked_count"] == 1
        assert body1["profile"]["stage"] == "genres"

        # Повторная отправка заменяет прежний результат той же игры
        r_res1_upd = client.post(
            f"/api/sessions/{sid}/results",
            json={"app_id": app1, "liked": True, "played_seconds": 210, "note": "затянуло"},
        )
        assert r_res1_upd.status_code == 201
        upd = r_res1_upd.json()
        assert upd["result"]["id"] == body1["result"]["id"]
        assert upd["result"]["liked"] is True
        assert upd["result"]["played_seconds"] == 210
        assert upd["profile"]["liked_count"] == 1
        assert upd["profile"]["stage"] == "personal"

        # Результат по текущей карточке без /answers тоже продвигает /next
        r_res2 = client.post(f"/api/sessions/{sid}/results", json={"app_id": app2, "liked": True})
        assert r_res2.status_code == 201
        card3 = client.post(f"/api/sessions/{sid}/next").json()
        assert card3["position"] == 3

        listed = client.get(f"/api/sessions/{sid}/results")
        assert listed.status_code == 200
        items = listed.json()
        validate_response("/api/sessions/{session_id}/results", "get", 200, items)
        assert [x["app_id"] for x in items] == [app1, app2]

        state = client.get(f"/api/sessions/{sid}").json()
        assert [c["app_id"] for c in state["liked"]] == [app1, app2]
        assert state["shown"][0]["result"] is True
        assert state["shown"][1]["result"] is True

    # Результаты переживают перезапуск сервера
    with TestClient(create_app(settings, recommender=rec)) as client2:
        listed2 = client2.get(f"/api/sessions/{sid}/results")
        assert listed2.status_code == 200
        assert len(listed2.json()) == 2


def test_live_stats_excludes_manual_sessions(rec, tmp_path: Path, monkeypatch, validate_response):
    settings = Settings(
        artifacts_dir=tmp_path / "artifacts",
        db_path=tmp_path / "stats.sqlite3",
        frontend_dist=tmp_path / "no-dist",
        session_mode="random",  # живой тест: режим выбирает сервер
    )
    choices = iter(["personal", "base"])
    monkeypatch.setattr(secrets, "choice", lambda _seq: next(choices))

    with TestClient(create_app(settings, recommender=rec)) as client:
        empty = client.get("/api/stats")
        assert empty.status_code == 200
        validate_response("/api/stats", "get", 200, empty.json())
        assert [m["mode"] for m in empty.json()["modes"]] == ["personal", "base"]
        assert all(m["sessions"] == 0 and m["median_played_seconds"] is None for m in empty.json()["modes"])

        # Ручная сессия не должна попадать в /api/stats
        s_manual = client.post("/api/sessions", json={"mode": "personal"}).json()["session_id"]
        c_manual = client.post(f"/api/sessions/{s_manual}/next").json()["card"]["app_id"]
        client.post(
            f"/api/sessions/{s_manual}/answers",
            json={"app_id": c_manual, "answer": "interesting", "next": False},
        )
        client.post(
            f"/api/sessions/{s_manual}/results",
            json={"app_id": c_manual, "liked": True, "played_seconds": 999},
        )

        # Случайная personal-сессия: 2 показа, 2 ответа (1/2 interesting), 2 результата (1/2 liked, сек: 60 и 180)
        s_pers = client.post("/api/sessions", json={}).json()["session_id"]
        c1 = client.post(f"/api/sessions/{s_pers}/next").json()["card"]["app_id"]
        c2 = client.post(
            f"/api/sessions/{s_pers}/answers",
            json={"app_id": c1, "answer": "interesting", "next": True},
        ).json()["next"]["card"]["app_id"]
        client.post(
            f"/api/sessions/{s_pers}/answers",
            json={"app_id": c2, "answer": "not_interesting", "next": False},
        )
        client.post(f"/api/sessions/{s_pers}/results", json={"app_id": c1, "liked": True, "played_seconds": 60})
        client.post(f"/api/sessions/{s_pers}/results", json={"app_id": c2, "liked": False, "played_seconds": 180})

        # Случайная base-сессия: 1 показ, 1 ответ (0 interesting), 1 результат (0 liked, сек: 30)
        s_base = client.post("/api/sessions", json={}).json()["session_id"]
        b1 = client.post(f"/api/sessions/{s_base}/next").json()["card"]["app_id"]
        client.post(f"/api/sessions/{s_base}/answers", json={"app_id": b1, "answer": "not_interesting", "next": False})
        client.post(f"/api/sessions/{s_base}/results", json={"app_id": b1, "liked": False, "played_seconds": 30})

        resp = client.get("/api/stats")
        assert resp.status_code == 200
        body = resp.json()
        validate_response("/api/stats", "get", 200, body)
        by_mode = {m["mode"]: m for m in body["modes"]}

        assert by_mode["personal"]["sessions"] == 1
        assert by_mode["personal"]["cards"] == 2
        assert by_mode["personal"]["interesting_share"] == 0.5
        assert by_mode["personal"]["results"] == 2
        assert by_mode["personal"]["liked_share"] == 0.5
        assert by_mode["personal"]["median_played_seconds"] == 120.0

        assert by_mode["base"]["sessions"] == 1
        assert by_mode["base"]["cards"] == 1
        assert by_mode["base"]["interesting_share"] == 0.0
        assert by_mode["base"]["results"] == 1
        assert by_mode["base"]["liked_share"] == 0.0
        assert by_mode["base"]["median_played_seconds"] == 30.0


def test_rate_limit_per_session(rec, tmp_path: Path):
    settings = Settings(
        artifacts_dir=tmp_path / "artifacts",
        db_path=tmp_path / "rl.sqlite3",
        frontend_dist=tmp_path / "no-dist",
        rate_limit_requests=3,
        rate_limit_window_seconds=60.0,
    )
    with TestClient(create_app(settings, recommender=rec)) as client:
        s1 = client.post("/api/sessions", json={"mode": "personal"}).json()["session_id"]
        s2 = client.post("/api/sessions", json={"mode": "personal"}).json()["session_id"]

        for _ in range(3):
            assert client.post(f"/api/sessions/{s1}/next").status_code == 200

        blocked = client.post(f"/api/sessions/{s1}/next")
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "rate_limited"
        assert int(blocked.headers["retry-after"]) >= 1

        # Другая сессия не затронута
        assert client.post(f"/api/sessions/{s2}/next").status_code == 200


def test_cli_export_csv_and_backup(rec, tmp_path: Path):
    db_path = tmp_path / "app.sqlite3"
    settings = Settings(artifacts_dir=tmp_path / "artifacts", db_path=db_path, frontend_dist=tmp_path / "no-dist")

    with TestClient(create_app(settings, recommender=rec)) as client:
        sid = client.post("/api/sessions", json={"genres": ["race"], "mode": "personal"}).json()["session_id"]
        app_id = client.post(f"/api/sessions/{sid}/next").json()["card"]["app_id"]
        client.post(f"/api/sessions/{sid}/answers", json={"app_id": app_id, "answer": "interesting", "next": False})
        client.post(
            f"/api/sessions/{sid}/results",
            json={"app_id": app_id, "liked": True, "played_seconds": 95, "note": "Иван test@example.com"},
        )

    csv_path = tmp_path / "exports" / "results.csv"
    assert api_cli_main(["export", "--db", str(db_path), "--out", str(csv_path)]) == 0
    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["session_id"] == sid
    assert rows[0]["app_id"] == str(app_id)
    assert rows[0]["mode"] == "personal"
    assert rows[0]["manual_mode"] == "1"
    assert rows[0]["genres"] == "race"
    assert rows[0]["answer"] == "interesting"
    assert rows[0]["liked"] == "1"
    assert rows[0]["played_seconds"] == "95"
    assert "note" not in rows[0]
    assert "test@example.com" not in csv_path.read_text(encoding="utf-8")

    backup_path = tmp_path / "backups" / "app-backup.sqlite3"
    assert api_cli_main(["backup", "--db", str(db_path), "--out", str(backup_path)]) == 0
    restored = Database(backup_path)
    try:
        with restored.read() as conn:
            res = restored.list_results(conn, sid)
            assert len(res) == 1
            assert res[0].app_id == app_id
            assert res[0].liked is True
    finally:
        restored.close()


def test_profile_and_vector_include(api_client, rec, validate_response):
    sid = api_client.post("/api/sessions", json={"genres": ["race"], "mode": "personal"}).json()["session_id"]
    card1 = api_client.post(f"/api/sessions/{sid}/next").json()
    app1 = card1["card"]["app_id"]
    api_client.post(f"/api/sessions/{sid}/answers", json={"app_id": app1, "answer": "interesting", "next": False})

    r = api_client.get(f"/api/sessions/{sid}/profile")
    assert r.status_code == 200
    prof = r.json()
    validate_response("/api/sessions/{session_id}/profile", "get", 200, prof)
    assert "vector" not in prof
    assert prof["stage"] == "personal"
    assert prof["genres"]
    assert prof["map"]["profile"] is not None
    assert [p["app_id"] for p in prof["map"]["liked"]] == [app1]

    r_vec = api_client.get(f"/api/sessions/{sid}/profile?include=vector")
    assert r_vec.status_code == 200
    vec = r_vec.json()["vector"]
    assert len(vec["content"]) == rec.meta["dims"]["content"]
    assert len(vec["cf"]) == rec.meta["dims"]["cf"]
    assert vec["norm"] > 0

    r_bad = api_client.get(f"/api/sessions/{sid}/profile?include=unknown")
    assert r_bad.status_code == 422
    assert r_bad.json()["code"] == "validation_error"


def test_explanations_snapshot_persists_and_base_mode(rec, tmp_path: Path, validate_response):
    db_path = tmp_path / "expl.sqlite3"
    settings = Settings(artifacts_dir=tmp_path / "artifacts", db_path=db_path, frontend_dist=tmp_path / "no-dist")

    with TestClient(create_app(settings, recommender=rec)) as client:
        sid = client.post("/api/sessions", json={"genres": ["race"], "mode": "personal"}).json()["session_id"]

        # До первого показа объяснения нет
        assert client.get(f"/api/sessions/{sid}/explanations/latest").status_code == 404

        c1 = client.post(f"/api/sessions/{sid}/next").json()
        app1 = c1["card"]["app_id"]
        expl1 = c1["explanation"]
        assert expl1["position"] == 1
        assert expl1["rank_change"] is None

        latest1 = client.get(f"/api/sessions/{sid}/explanations/latest")
        assert latest1.status_code == 200
        validate_response("/api/sessions/{session_id}/explanations/latest", "get", 200, latest1.json())
        assert latest1.json() == expl1

        # Продвигаем сессию на 3 шага: профиль меняется, но снимок 1-й карточки не пересчитывается
        cur = c1
        for _ in range(3):
            ans = client.post(
                f"/api/sessions/{sid}/answers",
                json={"app_id": cur["card"]["app_id"], "answer": "interesting", "next": True},
            ).json()
            cur = ans["next"]

        assert cur["explanation"]["rank_change"] is not None
        latest_now = client.get(f"/api/sessions/{sid}/explanations/latest").json()
        assert latest_now == cur["explanation"]

        snap1 = client.get(f"/api/sessions/{sid}/explanations/{app1}")
        assert snap1.status_code == 200
        validate_response("/api/sessions/{session_id}/explanations/{app_id}", "get", 200, snap1.json())
        assert snap1.json() == expl1
        assert client.get(f"/api/sessions/{sid}/explanations/99999999").status_code == 404

        # Режим base без жанров: basis == popular, без оценок реранкера
        sid_base = client.post("/api/sessions", json={"mode": "base"}).json()["session_id"]
        b1 = client.post(f"/api/sessions/{sid_base}/next").json()
        assert b1["explanation"]["basis"] == "popular"
        assert b1["explanation"]["scores"]["ranker"] is None
        assert b1["explanation"]["reasons"] == []
        validate_response("/api/sessions/{session_id}/next", "post", 200, b1)

    # Снимок объяснения читается из SQLite после перезапуска
    with TestClient(create_app(settings, recommender=rec)) as client2:
        assert client2.get(f"/api/sessions/{sid}/explanations/{app1}").json() == expl1


def test_delete_session_resets_profile_and_stats(api_client):
    """Полный сброс профиля: сессия со всеми ответами и результатами пропадает, сводка — без неё."""
    sid = api_client.post("/api/sessions", json={"genres": ["race"]}).json()["session_id"]
    card = api_client.post(f"/api/sessions/{sid}/next").json()["card"]
    nxt = api_client.post(f"/api/sessions/{sid}/answers", json={"app_id": card["app_id"], "answer": "interesting"})
    second = nxt.json()["next"]["card"]["app_id"]
    api_client.post(f"/api/sessions/{sid}/results", json={"app_id": second, "liked": True})
    before = {m["mode"]: m for m in api_client.get("/api/stats").json()["modes"]}
    assert sum(m["sessions"] for m in before.values()) == 1

    assert api_client.delete(f"/api/sessions/{sid}").status_code == 204
    assert api_client.get(f"/api/sessions/{sid}").status_code == 404
    assert api_client.get(f"/api/sessions/{sid}/results").status_code == 404
    after = api_client.get("/api/stats").json()["modes"]
    assert all(m["sessions"] == 0 and m["cards"] == 0 and m["results"] == 0 for m in after)
    again = api_client.delete(f"/api/sessions/{sid}")
    assert again.status_code == 404 and again.json()["code"] == "not_found"


def test_cli_reset_wipes_all_sessions(api_client, tmp_path: Path, capsys):
    """Админская очистка живого теста: без --yes ничего не удаляет, с --yes — все сессии."""
    from recommender.api.__main__ import main as cli

    db_path = tmp_path / "reset.sqlite3"
    db = Database(db_path)
    with db.transaction() as conn:
        for i in range(3):
            db.create_session(conn, f"00000000-0000-4000-8000-00000000000{i}", "personal", False, [])
    db.close()
    assert cli(["reset", "--db", str(db_path)]) == 1
    assert cli(["reset", "--db", str(db_path), "--yes"]) == 0
    assert "Удалено сессий: 3" in capsys.readouterr().out
    db = Database(db_path)
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    db.close()


def test_map_and_profile_points_have_z(api_client):
    """#57: карта трёхмерная — z не теряется в схемах ответа."""
    points = api_client.get("/api/map", params={"sample": 100}).json()["points"]
    assert all("z" in p for p in points)
    sid = api_client.post("/api/sessions", json={"genres": [], "mode": "personal"}).json()["session_id"]
    card = api_client.post(f"/api/sessions/{sid}/next").json()["card"]
    body = api_client.post(f"/api/sessions/{sid}/answers", json={"app_id": card["app_id"], "answer": "interesting"})
    profile_map = body.json()["profile"]["map"]
    assert "z" in profile_map["profile"] and "z" in profile_map["liked"][0]


def test_game_map_etag_changes_with_map_same_day(rec, tmp_path: Path):
    """Две сборки за один день (одинаковый built_at) с разной картой — разные ETag."""
    import copy

    other = copy.copy(rec)
    other.map_components = rec.map_components[::-1].copy()
    tags = []
    for model in (rec, other):
        db_path = tmp_path / f"{id(model)}.sqlite3"
        settings = Settings(artifacts_dir=tmp_path / "artifacts", db_path=db_path, frontend_dist=tmp_path / "x")
        with TestClient(create_app(settings, recommender=model)) as client:
            tags.append(client.get("/api/map").headers["etag"])
    assert other.meta["built_at"] == rec.meta["built_at"]
    assert tags[0] != tags[1]


def test_game_map_etag_and_304(api_client, rec, validate_response):
    r1 = api_client.get("/api/map")
    assert r1.status_code == 200
    body = r1.json()
    validate_response("/api/map", "get", 200, body)
    assert body["version"] == rec.meta["built_at"]
    assert len(body["points"]) == len(rec.games)
    etag = r1.headers["etag"]
    assert rec.meta["built_at"] in etag

    r_304 = api_client.get("/api/map", headers={"If-None-Match": etag})
    assert r_304.status_code == 304
    assert r_304.text == ""
    assert r_304.headers["etag"] == etag

    r_weak = api_client.get("/api/map", headers={"If-None-Match": f"W/{etag}"})
    assert r_weak.status_code == 304

    r_sample = api_client.get("/api/map?sample=100")
    assert r_sample.status_code == 200
    assert len(r_sample.json()["points"]) == len(rec.games)

    assert api_client.get("/api/map?sample=50").status_code == 422


def test_session_survives_model_catalog_change(rec, tmp_path: Path):
    """После обновления модели сессия в SQLite восстанавливается, даже если часть игр пропала из каталога."""
    from recommender.model import Recommender

    db_path = tmp_path / "swap.sqlite3"
    settings = Settings(artifacts_dir=tmp_path / "artifacts", db_path=db_path, frontend_dist=tmp_path / "no-dist")

    with TestClient(create_app(settings, recommender=rec)) as client1:
        sid = client1.post("/api/sessions", json={"genres": ["race"], "mode": "personal"}).json()["session_id"]
        c1 = client1.post(f"/api/sessions/{sid}/next").json()["card"]["app_id"]
        c2 = client1.post(
            f"/api/sessions/{sid}/answers",
            json={"app_id": c1, "answer": "interesting", "next": True},
        ).json()["next"]["card"]["app_id"]

    # Собираем уменьшенную модель без c1 и c2 (c2 оставалась без ответа)
    keep = [i for i, g in enumerate(rec.games) if g["app_id"] not in (c1, c2)]
    shrunk = Recommender(
        [rec.games[i] for i in keep],
        rec.vectors[keep],
        rec.pop[keep],
        rec.genres,
        rec.meta,
    )

    with TestClient(create_app(settings, recommender=shrunk)) as client2:
        state = client2.get(f"/api/sessions/{sid}")
        assert state.status_code == 200
        assert state.json()["shown"] == []
        assert state.json()["liked"] == []

        nxt = client2.post(f"/api/sessions/{sid}/next")
        assert nxt.status_code == 200
        assert nxt.json()["card"]["app_id"] not in (c1, c2)


def test_change_genres_keeps_answers_and_replaces_pending_card(api_client, validate_response):
    """ТЗ: смена жанров без сброса — ответы и понравившиеся остаются, неотвеченная карточка подбирается заново."""
    genres = [g["name"] for g in api_client.get("/api/genres").json()]
    sid = api_client.post("/api/sessions", json={"genres": [genres[0]], "mode": "personal"}).json()["session_id"]
    first = api_client.post(f"/api/sessions/{sid}/next").json()["card"]["app_id"]
    pending = api_client.post(f"/api/sessions/{sid}/answers", json={"app_id": first, "answer": "interesting"}).json()[
        "next"
    ]["card"]["app_id"]

    r = api_client.patch(f"/api/sessions/{sid}", json={"genres": [genres[1], genres[1]]})
    assert r.status_code == 200
    validate_response("/api/sessions/{session_id}", "patch", 200, r.json())
    assert r.json()["genres"] == [genres[1]]

    state = api_client.get(f"/api/sessions/{sid}").json()
    assert [s["card"]["app_id"] for s in state["shown"]] == [first]
    assert [c["app_id"] for c in state["liked"]] == [first]
    nxt = api_client.post(f"/api/sessions/{sid}/next").json()
    assert nxt["position"] == 2

    journal = api_client.get(f"/api/sessions/{sid}/journal").json()
    change = [e for e in journal["events"] if e["kind"] == "genres"]
    assert change == [{"at": change[0]["at"], "kind": "genres", "genres": [genres[1]], "replaced_app_id": pending}]

    bad = api_client.patch(f"/api/sessions/{sid}", json={"genres": ["no-such-genre"]})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_genre"
    validate_response("/api/sessions/{session_id}", "patch", 422, bad.json())
    missing = api_client.patch(f"/api/sessions/{uuid4()}", json={"genres": []})
    assert missing.status_code == 404
    validate_response("/api/sessions/{session_id}", "patch", 404, missing.json())


def test_launch_is_logged_and_keeps_card_on_genre_change(api_client, validate_response):
    """Переход в игру пишется в журнал; карточку, в которую уже перешли, смена жанров не выкидывает."""
    genres = [g["name"] for g in api_client.get("/api/genres").json()]
    sid = api_client.post("/api/sessions", json={"genres": [genres[0]]}).json()["session_id"]
    card = api_client.post(f"/api/sessions/{sid}/next").json()["card"]["app_id"]

    not_shown = api_client.post(f"/api/sessions/{sid}/launches", json={"app_id": 99999999})
    assert not_shown.status_code == 409 and not_shown.json()["code"] == "not_shown"
    validate_response("/api/sessions/{session_id}/launches", "post", 409, not_shown.json())
    for bad in ({"app_id": True}, {"app_id": card, "source": "tab"}, {}):
        r_bad = api_client.post(f"/api/sessions/{sid}/launches", json=bad)
        assert r_bad.status_code == 422
        validate_response("/api/sessions/{session_id}/launches", "post", 422, r_bad.json())
    unknown = api_client.post(f"/api/sessions/{uuid4()}/launches", json={"app_id": card})
    assert unknown.status_code == 404

    r = api_client.post(f"/api/sessions/{sid}/launches", json={"app_id": card})
    assert r.status_code == 201
    validate_response("/api/sessions/{session_id}/launches", "post", 201, r.json())
    assert r.json()["source"] == "window"
    api_client.post(f"/api/sessions/{sid}/launches", json={"app_id": card, "source": "link"})

    api_client.patch(f"/api/sessions/{sid}", json={"genres": [genres[1]]})
    assert api_client.post(f"/api/sessions/{sid}/next").json()["card"]["app_id"] == card
    events = api_client.get(f"/api/sessions/{sid}/journal").json()["events"]
    assert [e.get("source") for e in events if e["kind"] == "launch"] == ["window", "link"]
    assert "replaced_app_id" not in next(e for e in events if e["kind"] == "genres")


def test_journal_orders_all_event_kinds(api_client, rec, validate_response):
    """Журнал по ТЗ: показы, ответы, переходы, результаты и смены жанров по времени, с названиями игр."""
    sid = api_client.post("/api/sessions", json={"genres": ["race"]}).json()["session_id"]
    first = api_client.post(f"/api/sessions/{sid}/next").json()["card"]
    second = api_client.post(
        f"/api/sessions/{sid}/answers", json={"app_id": first["app_id"], "answer": "not_interesting"}
    ).json()["next"]["card"]
    api_client.post(f"/api/sessions/{sid}/launches", json={"app_id": second["app_id"], "source": "link"})
    api_client.post(f"/api/sessions/{sid}/results", json={"app_id": second["app_id"], "liked": True})

    r = api_client.get(f"/api/sessions/{sid}/journal")
    assert r.status_code == 200
    validate_response("/api/sessions/{session_id}/journal", "get", 200, r.json())
    events = r.json()["events"]
    assert [e["kind"] for e in events] == ["impression", "answer", "impression", "launch", "result"]
    assert [e["at"] for e in events] == sorted(e["at"] for e in events)
    assert events[0] == {
        "at": events[0]["at"],
        "kind": "impression",
        "position": 1,
        "app_id": first["app_id"],
        "title": first["title"],
    }
    assert events[1]["answer"] == "not_interesting"
    assert events[4]["liked"] is True and events[4]["title"] == second["title"]

    missing = api_client.get(f"/api/sessions/{uuid4()}/journal")
    assert missing.status_code == 404
    validate_response("/api/sessions/{session_id}/journal", "get", 404, missing.json())
    assert api_client.delete(f"/api/sessions/{sid}").status_code == 204
    assert api_client.get(f"/api/sessions/{sid}/journal").status_code == 404


def test_cli_journal_export(rec, tmp_path: Path):
    db_path = tmp_path / "journal.sqlite3"
    settings = Settings(artifacts_dir=tmp_path / "artifacts", db_path=db_path, frontend_dist=tmp_path / "no-dist")
    with TestClient(create_app(settings, recommender=rec)) as client:
        sid = client.post("/api/sessions", json={"genres": ["race"]}).json()["session_id"]
        app_id = client.post(f"/api/sessions/{sid}/next").json()["card"]["app_id"]
        client.post(f"/api/sessions/{sid}/launches", json={"app_id": app_id})
        client.patch(f"/api/sessions/{sid}", json={"genres": []})

    out = tmp_path / "exports" / "journal.csv"
    assert api_cli_main(["journal", "--db", str(db_path), "--out", str(out)]) == 0
    with out.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["kind"] for r in rows] == ["impression", "launch", "genres"]
    assert rows[1]["source"] == "window" and rows[1]["app_id"] == str(app_id)
    assert rows[2]["genres"] == "" and all(r["session_id"] == sid for r in rows)
