"""Данные панели (#43): профиль в векторах и объяснение выбора — по смыслу и по схемам docs/openapi.yaml."""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pytest
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from recommender import Recommender
from recommender.evaluate import make_users
from recommender.rerank import simulate, train

from .conftest import PUZZLE_IDS, RACE_IDS, RACE_WORDS
from .test_sequence import random_sequence

SPEC = yaml.safe_load((Path(__file__).resolve().parents[1] / "docs" / "openapi.yaml").read_text(encoding="utf-8"))
REGISTRY = Registry().with_resource("urn:spec", Resource.from_contents(SPEC, default_specification=DRAFT202012))


def assert_schema(name: str, value: object) -> None:
    validator = Draft202012Validator({"$ref": f"urn:spec#/components/schemas/{name}"}, registry=REGISTRY)
    errors = [f"{list(e.path)}: {e.message}" for e in validator.iter_errors(value)]
    assert not errors, "\n".join(errors)


@pytest.fixture(scope="module")
def ranked(rec, dataset):
    """Та же модель с реранкером и SASRec: объяснение по вкладам признаков и «истории»."""
    r = copy.copy(rec)
    users = make_users(dataset.plays, dataset.genres)[::3]
    r.ranker = train(simulate(rec, users, cards=20, steps=6, negatives=20), min_child_samples=5, n_estimators=30)
    r.sequence = random_sequence(len(r.games))
    return r


# --- профиль ----------------------------------------------------------------------------------------------


def test_profile_stages(rec):
    assert rec.profile_view()["stage"] == "popular"
    assert rec.profile_view(genres=["race"])["stage"] == "genres"
    assert rec.profile_view(liked=[RACE_IDS[0]], shown=[RACE_IDS[0]])["stage"] == "personal"
    # режим без модели: выдача держится на жанрах, а не на ответах
    assert rec.profile_view(liked=[RACE_IDS[0]], genres=["race"], personal=False)["stage"] == "genres"


def test_profile_moves_to_liked_genre(rec):
    liked = PUZZLE_IDS[:4]
    view = rec.profile_view(liked=liked, disliked=RACE_IDS[:2], shown=liked + RACE_IDS[:2])
    affinity = {g["name"]: g for g in view["genres"]}
    assert affinity["puzzles"]["affinity"] > 0 > affinity["race"]["affinity"]
    assert affinity["puzzles"]["liked"] == 4 and affinity["race"]["disliked"] == 2
    assert view["genres"][0]["name"] == "puzzles"  # по убыванию близости
    assert (view["liked_count"], view["disliked_count"], view["shown_count"]) == (4, 2, 6)


def test_profile_keywords_closest_and_map(rec):
    empty = rec.profile_view()
    assert empty["keywords"] == [] and empty["closest_games"] == [] and empty["map"]["profile"] is None

    liked = RACE_IDS[:3]
    view = rec.profile_view(liked=liked, shown=liked)
    words = [k["word"] for k in view["keywords"]]
    assert words and set(words) & set(RACE_WORDS)
    assert view["keywords"][0]["weight"] == 1.0
    closest = [g["app_id"] for g in view["closest_games"]]
    assert closest and not set(closest) & set(liked)  # показанные исключены
    assert all(a in RACE_IDS for a in closest[:5])
    assert view["map"]["profile"] is not None
    assert [p["app_id"] for p in view["map"]["liked"]] == liked
    assert_schema("Profile", view)


def test_profile_vector_on_request(rec):
    assert "vector" not in rec.profile_view(liked=[RACE_IDS[0]])
    vector = rec.profile_view(liked=[RACE_IDS[0]], include_vector=True)["vector"]
    dims = rec.meta["dims"]
    assert len(vector["content"]) == dims["content"] and len(vector["cf"]) == dims["cf"]
    assert vector["norm"] > 0


def test_game_map_points(rec):
    points = rec.game_map()
    assert len(points) == len(rec.games)
    assert {"app_id", "x", "y"} <= points[0].keys() and "genre" in points[0]
    assert len(rec.game_map(sample=10)) == 10
    assert_schema("GameMap", {"version": rec.meta["built_at"], "points": points})
    # похожие лежат рядом: центры двух кластеров на карте разнесены сильнее, чем разброс внутри
    xy = {p["app_id"]: (p["x"], p["y"]) for p in points}
    race = np.array([xy[a] for a in RACE_IDS])
    puzzle = np.array([xy[a] for a in PUZZLE_IDS])
    assert np.linalg.norm(race.mean(0) - puzzle.mean(0)) > race.std(0).sum()


# --- объяснение -------------------------------------------------------------------------------------------


def test_recommend_matches_next_and_schema(rec, ranked):
    for model in (rec, ranked):
        for state in ({}, {"genres": ["race", "puzzles"]}, {"liked": [RACE_IDS[1]], "shown": [RACE_IDS[1]]}):
            card, why = model.recommend(**state)
            assert card.app_id == model.next(**state)[0].app_id  # тот же выбор, что у next()
            assert why["app_id"] == card.app_id and why["position"] == len(state.get("shown", [])) + 1
            assert_schema("Explanation", why)


def test_basis_before_first_like(rec):
    _, why = rec.recommend(genres=["puzzles"])
    assert why["basis"] == "genres" and "Головоломки" in why["summary"]
    _, why = rec.recommend()
    assert why["basis"] == "popular" and why["similar_to"] == [] and why["sequence"] is None
    assert why["rank_change"] is None  # первая карточка — сравнивать не с чем


def test_preferences_with_similar_games(rec):
    liked = RACE_IDS[:2]
    card, why = rec.recommend(liked=liked, shown=liked)
    assert why["basis"] in ("preferences", "history")
    assert card.app_id in RACE_IDS
    assert why["similar_to"] and all(s["similarity"] >= 0.4 for s in why["similar_to"])
    assert {s["app_id"] for s in why["similar_to"]} <= set(liked)
    assert why["reasons"] and why["reasons"][0]["group"] == "formula"  # без реранкера — вклад формулы
    scores = why["scores"]
    assert scores["ranker"] is None and scores["candidate_rank"] >= 1 and scores["formula_rank"] >= 1
    assert len(why["alternatives"]) == 3 and card.app_id not in {a["app_id"] for a in why["alternatives"]}


def test_ranker_reasons_and_history(ranked):
    liked = PUZZLE_IDS[:3]
    _, why = ranked.recommend(liked=liked, shown=liked)
    assert 0 < len(why["reasons"]) <= 6
    contributions = [abs(r["contribution"]) for r in why["reasons"]]
    assert contributions == sorted(contributions, reverse=True)
    assert why["scores"]["ranker"] is not None
    assert [g["app_id"] for g in why["sequence"]["input"]] == liked and why["sequence"]["rank"] >= 1
    assert why["basis"] in ("preferences", "history", "quality")


def test_base_mode_explanation(ranked):
    _, why = ranked.recommend(liked=[RACE_IDS[0]], shown=[RACE_IDS[0]], personal=False)
    assert why["basis"] == "popular" and why["reasons"] == [] and why["scores"]["ranker"] is None
    _, why = ranked.recommend(genres=["race"], personal=False)
    assert why["basis"] == "genres"


def test_rank_change_after_answer(rec):
    """Пример для защиты: после «интересно» на гонку следующая гонка была глубоко в выдаче, а стала первой."""
    first = rec.next()[0].app_id
    liked = [RACE_IDS[3] if first != RACE_IDS[3] else RACE_IDS[4]]
    card, why = rec.recommend(liked=liked, shown=[first, *liked])
    change = why["rank_change"]
    title = rec.games[rec.row[liked[0]]]["title"]
    assert change["answer"] == {"app_id": liked[0], "title": title, "answer": "interesting"}
    assert change["after"] == 1 and change["before"] is not None and change["before"] > 5
    assert card.app_id in RACE_IDS


def test_map_is_3d(rec):
    """#57: карта трёхмерная — у точек, у ответов и у профиля есть z."""
    assert rec.map_components.shape[0] == 3
    assert all("z" in p for p in rec.game_map(sample=10))
    view = rec.profile_view(liked=RACE_IDS[:2], shown=RACE_IDS[:2])
    assert "z" in view["map"]["profile"] and all("z" in p for p in view["map"]["liked"])


def test_flat_map_artifacts_get_third_axis(rec, tmp_path):
    """Артефакты с плоской картой (до #57) при загрузке получают третью ось; первые две не меняются."""
    flat = copy.copy(rec)
    flat.map_components = rec.map_components[:2].copy()
    flat.save(tmp_path)
    loaded = Recommender.load(tmp_path)
    assert loaded.map_components.shape[0] == 3
    np.testing.assert_allclose(loaded.map_components[:2], rec.map_components[:2], atol=1e-6)


def test_artifacts_keep_map_and_keywords(rec, tmp_path):
    rec.save(tmp_path)
    loaded = Recommender.load(tmp_path)
    np.testing.assert_allclose(loaded.map_components, rec.map_components)
    assert loaded.keywords.words == rec.keywords.words
    state = {"liked": RACE_IDS[:2], "shown": RACE_IDS[:2]}
    assert loaded.profile_view(**state)["keywords"] == rec.profile_view(**state)["keywords"]
