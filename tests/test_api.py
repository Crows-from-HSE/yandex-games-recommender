"""Тесты FastAPI-бэкенда демо-стенда и сверка ответов с docs/openapi.yaml."""

from __future__ import annotations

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
    assert s_auto["mode"] in ("personal", "base")
    assert s_auto["genres"] == []

    modes = {api_client.post("/api/sessions", json={}).json()["mode"] for _ in range(40)}
    assert modes == {"personal", "base"}

    for bad_payload in (
        {"genres": ["nonexistent_genre"]},
        {"genres": ["race"] * 11},
        {"mode": "random"},
    ):
        r = api_client.post("/api/sessions", json=bad_payload)
        assert r.status_code == 422
        validate_response("/api/sessions", "post", 422, r.json())


def test_next_idempotent_without_answer_and_session_flow(api_client, validate_response):
    sid = api_client.post("/api/sessions", json={"genres": ["race"], "mode": "personal"}).json()["session_id"]

    first = api_client.post(f"/api/sessions/{sid}/next")
    assert first.status_code == 200
    card1 = first.json()
    validate_response("/api/sessions/{session_id}/next", "post", 200, card1)
    assert card1["exhausted"] is False
    assert card1["position"] == 1
    assert "explanation" not in card1
    assert "profile" not in card1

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
        assert current == {"exhausted": True}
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
        AnswerRecord(seq=1, app_id=100, answer="interesting", updated_at="2026-12-12T10:00:01Z"),
        AnswerRecord(seq=2, app_id=200, answer="not_interesting", updated_at="2026-12-12T10:00:02Z"),
        AnswerRecord(seq=3, app_id=300, answer="interesting", updated_at="2026-12-12T10:00:03Z"),
    ]
    results = [
        ResultRecord(id=1, app_id=100, liked=False, updated_at="2026-12-12T10:01:00Z"),
        ResultRecord(id=2, app_id=200, liked=True, updated_at="2026-12-12T10:02:00Z"),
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
