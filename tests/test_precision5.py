"""Протокол ТЗ (Precision@5): разметка, разделение на обратную связь и проверку, отсутствие утечки меток."""

from __future__ import annotations

import copy
import json

from recommender import precision5
from recommender.precision5 import evaluate, make_testset, table

from .conftest import PUZZLE_IDS, RACE_IDS

PROFILES = (("race", "Любитель гонок"), ("puzzles", "Любитель головоломок"))


def small_testset(rec):
    return make_testset(rec, profiles=PROFILES, check_size=30, per_profile=8, feedback=3, pool=60)


def test_testset_split_and_labels(rec):
    t = small_testset(rec)
    check = set(t["check_set"])
    for p in t["profiles"]:
        feedback = set(p["interesting"]) | set(p["not_interesting"])
        assert not feedback & check  # обратная связь и проверка не пересекаются
        assert len(p["interesting"]) == len(p["not_interesting"]) == 3
        assert set(p["relevant_in_check"]) <= check
    race = next(p for p in t["profiles"] if p["id"] == "race")
    assert set(race["interesting"]) <= set(RACE_IDS) and not set(race["not_interesting"]) & set(RACE_IDS)
    assert set(race["relevant_in_check"]) == check & set(RACE_IDS)  # разметка — по жанру каталога
    assert {g["id"] for g in t["catalog"]} >= check  # тестовый каталог: id, название, описание, жанры, URL
    assert {"id", "title", "description", "genres", "url"} <= t["catalog"][0].keys()
    assert "ТЕСТОВЫЕ ДАННЫЕ" in t["meta"]["note"]


def test_personal_beats_fixed_order(rec):
    results = evaluate(rec, small_testset(rec), repeats=2)
    mean = results["mean"]
    assert mean["model"] > mean["popularity"] and mean["model"] > mean["catalog"]
    assert results["latency_ms"]["p50"] > 0
    md = table(results)
    assert "Среднее" in md and "Любитель гонок" in md


def test_labels_do_not_affect_ranking(rec):
    """Метки проверочного набора не участвуют в ранжировании: другая разметка меняет только Precision, не выдачу."""
    t = small_testset(rec)
    relabeled = copy.deepcopy(t)
    for p in relabeled["profiles"]:
        p["relevant_in_check"] = list(PUZZLE_IDS)  # нарочно «неправильная» разметка
    a, b = evaluate(rec, t, repeats=1), evaluate(rec, relabeled, repeats=1)
    assert a["top"] == b["top"]
    assert a["profiles"] != b["profiles"]


def test_run_writes_files(rec, tmp_path, monkeypatch):
    rec.save(tmp_path / "artifacts")
    monkeypatch.setattr(precision5, "PROFILES", PROFILES)
    monkeypatch.setattr(precision5, "make_testset", lambda r: small_testset(r))
    results = precision5.run(tmp_path / "artifacts", make=True, root=tmp_path)
    saved = json.loads((tmp_path / precision5.RESULTS_FILE).read_text(encoding="utf-8"))
    assert saved["mean"] == results["mean"]
    assert (tmp_path / precision5.TESTSET_FILE).exists()
