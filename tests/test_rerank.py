from __future__ import annotations

import copy

import numpy as np
import pandas as pd
import pytest

from recommender import Recommender
from recommender.evaluate import evaluate, make_users
from recommender.rerank import FEATURES, Context, TrainingData, features, history_groups, simulate, train

from .conftest import PUZZLE_IDS, RACE_IDS

TINY = {"min_child_samples": 5, "n_estimators": 30}


@pytest.fixture(scope="module")
def ranker(rec, dataset):
    users = make_users(dataset.plays, dataset.genres)[::3]
    data = simulate(rec, users, cards=20, steps=6, negatives=20)
    return train(data, **TINY)


def test_features_shape_and_missing_context(rec):
    rows = np.arange(10)
    formula = rec.scores(personal=True)
    empty = features(rec, Context(), rows, formula)
    assert empty.shape == (10, len(FEATURES))
    assert np.isnan(empty[:, FEATURES.index("cf_like_mean")]).all()  # без «интересно» — пропуск, не ноль
    ctx = Context(liked=rec.rows(RACE_IDS[:2]), shown=rec.rows(RACE_IDS[:2]))
    x = features(rec, ctx, np.array(rec.rows([RACE_IDS[5], PUZZLE_IDS[5]])), formula)
    like = FEATURES.index("ct_like_mean")
    assert x[0, like] > x[1, like]  # гонка ближе к лайкнутым гонкам, чем головоломка
    assert x[0, FEATURES.index("n_liked")] == 2 and x[0, FEATURES.index("step")] == 2


def test_simulate_groups_have_positives_and_negatives(rec, dataset):
    data = simulate(rec, make_users(dataset.plays, dataset.genres)[:10], cards=15, steps=5, negatives=10)
    assert data.x.shape == (len(data.y), len(FEATURES)) and data.group.sum() == len(data.y)
    start, sorted_groups = 0, 0
    for g in data.group:
        labels = data.y[start : start + g]
        assert 0 < labels.sum() < g
        sorted_groups += bool((np.diff(labels) <= 0).all())  # все положительные строго в начале
        start += g
    assert sorted_groups < len(data.group) / 2


def test_history_groups_are_returning_players(rec, dataset):
    users = make_users(dataset.plays, dataset.genres)[:10]
    data = history_groups(rec, users, prefixes=(1, 3), negatives=10)
    assert data.x.shape == (len(data.y), len(FEATURES)) and data.group.sum() == len(data.y)
    x = data.x
    assert (x[:, FEATURES.index("n_disliked")] == 0).all()  # только «интересно» из истории
    assert set(np.unique(x[:, FEATURES.index("n_liked")])) <= {1, 3}
    assert (x[:, FEATURES.index("step")] == x[:, FEATURES.index("n_liked")]).all()
    both = TrainingData.concat([simulate(rec, users, cards=15, steps=5, negatives=10), data])
    assert both.group.sum() == len(both.y) == len(both.x) and set(both.users) <= set(range(len(users)))
    train(both, **TINY)


def test_training_data_cached_in_two_parts(rec, dataset, tmp_path, monkeypatch):
    from recommender import rerank

    users = make_users(dataset.plays, dataset.genres)[:6]
    first = rerank.training_data(rec, users, cache=tmp_path / "rd")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["rd-history.npz", "rd-sessions.npz"]
    monkeypatch.setattr(rerank, "simulate", lambda *a, **k: pytest.fail("повтор должен брать кеш"))
    again = rerank.training_data(rec, users, cache=tmp_path / "rd")
    assert np.array_equal(first.y, again.y) and np.array_equal(first.group, again.group)


def test_ranker_in_recommender_and_artifacts(rec, ranker, tmp_path):
    r = copy.copy(rec)
    r.ranker = ranker
    cards = r.next(liked=[PUZZLE_IDS[1]], shown=[PUZZLE_IDS[1]], k=5)
    assert len(cards) == 5 and len({c.app_id for c in cards}) == 5
    r.save(tmp_path)
    loaded = Recommender.load(tmp_path)
    assert loaded.ranker is not None
    assert [c.app_id for c in loaded.next(liked=[PUZZLE_IDS[1]], k=5)] == [
        c.app_id for c in r.next(liked=[PUZZLE_IDS[1]], k=5)
    ]
    s = r.personal_scores(liked=[PUZZLE_IDS[1]])
    assert np.isfinite(s).sum() <= 300 and s[r.row[PUZZLE_IDS[1]]] == -np.inf


def test_artifacts_without_ranker_load_formula(rec, tmp_path):
    rec.save(tmp_path)
    assert Recommender.load(tmp_path).ranker is None


def test_importance_sums_to_one(ranker):
    imp = ranker.importance()
    assert [f for f, _ in imp] != [] and abs(sum(v for _, v in imp) - 1) < 1e-6 or sum(v for _, v in imp) == 0


def test_evaluate_with_ranker_and_reviews(dataset):
    rng = np.random.default_rng(0)
    rows = []
    for a in range(30):  # авторы любят свой кластер и ставят 1★ чужому
        own, other = (RACE_IDS, PUZZLE_IDS) if a % 2 else (PUZZLE_IDS, RACE_IDS)
        for t in range(8):
            good = t % 2 == 0
            app = int(rng.choice(own if good else other))
            rows.append({"author_id": f"a{a}", "app_id": app, "rating": 5 if good else 1, "created_at": t})
    reviews = pd.DataFrame(rows).drop_duplicates(["author_id", "app_id"])
    tables = evaluate(dataset, users=20, session_users=5, ranker=True, ranker_users=40, reviews=reviews)
    names = tables["static"]["выдача"].tolist()
    assert names == ["базовая: популярность", "персональная: формула", "персональная: реранкер"]
    explicit = tables["explicit"].set_index("выдача")["AUC 4–5★ против 1–2★"]
    assert explicit["персональная: формула"] > 0.9  # кластеры разделимы, формула должна это видеть
    assert len(tables["importance"]) == len(FEATURES)


def test_quality_weight_lifts_high_rated_games(rec, ranker):
    r = copy.copy(rec)
    r.ranker = ranker
    r.diversity = r.ranker_diversity = r.developer_penalty = 0
    r.quality_z = np.zeros(len(r.games), dtype=np.float32)
    star = r.row[PUZZLE_IDS[20]]
    r.quality_z[star] = 10
    r.quality_weight = 100
    assert r.next(liked=[PUZZLE_IDS[1]], k=1)[0].app_id == PUZZLE_IDS[20]
    ctx = Context(liked=[r.row[PUZZLE_IDS[1]]])
    rows = np.array([star, r.row[PUZZLE_IDS[2]]])
    s = r.ranker_scores(ctx, rows)
    assert s[0] > s[1]


def test_quality_is_bayesian_average(rec):
    r = copy.copy(rec)
    one = {"scores": [0, 0, 0, 0, 1]}  # одна пятёрка — почти априорное среднее
    many = {"scores": [0, 0, 0, 0, 500]}  # 500 пятёрок — действительно хорошая игра
    bad = {"scores": [300, 0, 0, 0, 0]}
    r.games = [*r.games[:-3], {**r.games[-3], **one}, {**r.games[-2], **many}, {**r.games[-1], **bad}]
    z = r._quality_z()
    assert z[-2] > z[-3] > z[-1]


def test_quality_floor_sinks_worst_games(rec, ranker):
    r = copy.copy(rec)
    r.ranker = ranker
    r.diversity = r.ranker_diversity = r.developer_penalty = r.ranker_developer_penalty = 0
    r.quality_weight = 0
    first = r.next(liked=[PUZZLE_IDS[1]], k=1)[0].app_id
    r.quality_z = np.zeros(len(r.games), dtype=np.float32)
    r.quality_z[r.row[first]] = -5  # единственная плохая игра
    r.quality_floor = 0.01
    assert first not in [c.app_id for c in r.next(liked=[PUZZLE_IDS[1]], k=5)]
