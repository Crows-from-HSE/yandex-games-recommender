from __future__ import annotations

import csv

import pytest

from yagames import gender
from yagames.gender import infer_gender


@pytest.mark.parametrize(
    ("display_name", "expected"),
    [
        ("Анна Смирнова", "f"),
        ("Иван Петров", "m"),
        ("Кристина", "f"),
        ("Никита", "m"),
        ("Саша Иванова", "f"),  # имя двусмысленное — решает фамилия
        ("Женя Петров", "m"),
        ("Саша", None),
        ("Игрок", None),
        ("Ivan Petrov", None),
        ("", None),
        (None, None),
    ],
)
def test_infer_gender(display_name, expected):
    assert infer_gender(display_name) == expected


def test_run_writes_only_gender_and_resumes(tmp_path, monkeypatch):
    players = tmp_path / "players.csv"
    with players.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["nickname", "status"])
        w.writerows([["a", "ok"], ["b", "ok"], ["c", "ok"], ["gone", "missing"]])
    names = {"a": "Анна Смирнова", "b": "Иван Петров", "c": "Pro100"}
    calls = []

    class FakeApi:
        def __init__(self, *args, **kwargs):
            pass

        async def player_profile(self, nick):
            calls.append(nick)
            if nick == "c" and calls.count("c") == 1:
                raise RuntimeError("сеть")
            return {"displayName": names[nick]}

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(gender, "YandexGamesApi", FakeApi)
    monkeypatch.setattr(gender, "new_session", lambda timeout: FakeSession())
    out = tmp_path / "gender.csv"
    gender.run(players, out, 2, 1.0)
    gender.run(players, out, 2, 1.0)  # упавший «c» докачивается, остальные не повторяются

    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert rows == [{"nickname": "a", "gender": "f"}, {"nickname": "b", "gender": "m"}, {"nickname": "c", "gender": ""}]
    assert sorted(calls) == ["a", "b", "c", "c"]
    assert "Анна" not in out.read_text(encoding="utf-8")  # имена на диск не попадают
