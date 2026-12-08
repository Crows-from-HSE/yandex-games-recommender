from __future__ import annotations

import numpy as np

from recommender import Recommender
from recommender.__main__ import main
from recommender.evaluate import evaluate

from .conftest import ADULT_ID, HIDDEN_ID, PER_CLUSTER, PUZZLE_IDS, RACE_IDS


def test_load_drops_adult_and_hidden_games(dataset):
    ids = set(dataset.games.app_id)
    assert ADULT_ID not in ids and HIDDEN_ID not in ids
    assert len(ids) == 2 * PER_CLUSTER


def test_artifacts_roundtrip(rec, tmp_path):
    rec.save(tmp_path)
    loaded = Recommender.load(tmp_path)
    assert loaded.games == rec.games
    np.testing.assert_allclose(loaded.vectors, rec.vectors)
    assert loaded.next(liked=[RACE_IDS[0]], k=5) == rec.next(liked=[RACE_IDS[0]], k=5)


def test_onboarding_genres_skip_service_ones(rec):
    names = [g["name"] for g in rec.onboarding_genres()]
    assert "new" not in names
    assert {"race", "puzzles", "casual"} <= set(names)


def test_liked_game_pulls_its_cluster_and_explains(rec):
    cards = rec.next(liked=[PUZZLE_IDS[3]], k=10)
    assert all(c.app_id in PUZZLE_IDS for c in cards)
    assert all(c.because == PUZZLE_IDS[3] for c in cards)
    assert cards[0].because_title == "puzzles 3"


def test_no_explanation_for_unrelated_like(rec):
    cards = rec.next(liked=[PUZZLE_IDS[0]], genres=["race"], shown=PUZZLE_IDS, k=3)
    assert all(c.app_id in RACE_IDS and c.because is None for c in cards)


def test_disliked_cluster_goes_down(rec):
    cards = rec.next(disliked=RACE_IDS[:3], k=10)
    assert all(c.app_id in PUZZLE_IDS for c in cards)


def test_onboarding_genre_sets_start(rec):
    for personal in (True, False):
        cards = rec.next(genres=["race"], k=10, personal=personal)
        assert all(c.app_id in RACE_IDS for c in cards), personal


def test_baseline_is_popularity_without_explanation(rec):
    cards = rec.next(k=3, personal=False)
    assert cards[0].app_id in (RACE_IDS[0], PUZZLE_IDS[0])
    assert all(c.because is None for c in cards)


def test_shown_and_unknown_ids(rec):
    shown = RACE_IDS + PUZZLE_IDS[:-2]
    cards = rec.next(liked=[ADULT_ID, 424242], shown=shown, k=10)
    assert {c.app_id for c in cards} == set(PUZZLE_IDS[-2:])
    assert rec.next(shown=RACE_IDS + PUZZLE_IDS) == []


def test_card_fields(rec):
    c = rec.next(genres=["race"])[0]
    assert c.title and c.description and c.play_url.startswith("https://yandex.ru/games/app/")
    assert c.genres[0] in {"Гоночные игры", "Казуальные", "Новые"}
    assert c.to_dict()["app_id"] == c.app_id


def test_evaluate_personal_beats_baseline(dataset):
    tables = evaluate(dataset, users=20, session_users=10)
    static = tables["static"].set_index("выдача")
    assert static.loc["персональная: формула", "HR@10"] >= static.loc["базовая: популярность", "HR@10"]
    assert len(tables["session"]) == 2


def test_cli_build_and_demo(export_dir, tmp_path, capsys):
    assert main(["build", "--data", str(export_dir), "--out", str(tmp_path)]) == 0
    assert main(["demo", "--artifacts", str(tmp_path), "--liked", str(RACE_IDS[1]), "-k", "2"]) == 0
    assert "похожа на «race 1»" in capsys.readouterr().out


def test_card_hides_collections_and_names_all_genres(rec):
    card = rec.next(genres=["race"], k=1)[0]  # у RACE_IDS[0] есть подборка «Новые»
    first = rec.next(liked=[], shown=[], k=60, personal=False)
    titles = {t for c in first for t in c.genres}
    assert "Новые" not in titles and "new" not in titles
    assert all(t in {"Гоночные игры", "Головоломки", "Казуальные"} for t in titles)
    assert card.genres
