from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from recommender.build import build
from recommender.rerank import FEATURES, Context, features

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


def test_female_share_is_ranker_feature(gendered):
    r = build(gendered)
    rows = np.array([r.row[RACE_IDS[3]], r.row[PUZZLE_IDS[3]]])
    x = features(r, Context(), rows, r.scores(personal=True))
    col = x[:, FEATURES.index("item_female_share")]
    assert col[1] > col[0]
