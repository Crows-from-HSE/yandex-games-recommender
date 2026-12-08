from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from recommender.build import build
from recommender.evaluate import make_users
from recommender.rerank import FEATURES, GENDER_FEATURES, Context, TrainingData, features

from .conftest import PUZZLE_IDS, RACE_IDS


@pytest.fixture(scope="module")
def gendered(dataset):
    """Игроки в гонки («r…») — юноши, в головоломки («p…») — девушки; у каждого пятого пол неизвестен."""
    nicks = sorted(dataset.plays.nickname.unique())
    gender = pd.Series({n: ("m" if n.startswith("r") else "f") for i, n in enumerate(nicks) if i % 5})
    return replace(dataset, gender=gender)


def test_female_share_by_cluster_and_missing_without_gender(gendered, rec):
    r = build(gendered)
    share = r.female_share
    assert share[[r.row[a] for a in RACE_IDS]].max() < 0.3
    assert share[[r.row[a] for a in PUZZLE_IDS]].min() > 0.7
    assert np.isnan(rec.female_share).all()  # без player_gender.csv доля неизвестна


def test_gender_features_values(gendered):
    r = build(gendered)
    rows = np.array([r.row[RACE_IDS[3]], r.row[PUZZLE_IDS[3]]])
    formula = r.scores(personal=True)
    fit = FEATURES.index("gender_fit")
    girl = features(r, Context(gender="f"), rows, formula)
    assert girl[0, FEATURES.index("user_female")] == 1 and girl[1, fit] > girl[0, fit]
    boy = features(r, Context(gender="m"), rows, formula)
    assert boy[0, fit] > boy[1, fit]
    unknown = features(r, Context(), rows, formula)
    assert np.isnan(unknown[:, [FEATURES.index("user_female"), fit]]).all()


def test_make_users_carries_gender(gendered):
    users = make_users(gendered.plays, gendered.genres, gendered.gender)
    assert {u.gender for u in users} == {"m", "f", None}


def test_training_data_without_masks_columns():
    x = np.ones((4, len(FEATURES)), dtype=np.float32)
    data = TrainingData(x, np.array([1, 0, 1, 0.0]), np.array([2, 2]), np.array([0, 1]))
    masked = data.without(GENDER_FEATURES)
    cols = [FEATURES.index(c) for c in GENDER_FEATURES]
    assert np.isnan(masked.x[:, cols]).all() and not np.isnan(np.delete(masked.x, cols, axis=1)).any()
    assert not np.isnan(data.x).any()  # исходные данные не тронуты
