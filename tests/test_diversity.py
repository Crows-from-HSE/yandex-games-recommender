from __future__ import annotations

import copy

import pytest

from .conftest import PUZZLE_IDS, RACE_IDS


@pytest.fixture
def fresh(rec):
    """Своя копия: тесты меняют параметры разнообразия."""
    return copy.copy(rec)


def test_strong_diversity_mixes_clusters(fresh):
    fresh.diversity = 0
    plain = fresh.next(liked=[RACE_IDS[1]], shown=[RACE_IDS[1]], k=5)
    assert all(c.app_id in RACE_IDS for c in plain)
    fresh.diversity = 5
    mixed = fresh.next(liked=[RACE_IDS[1]], shown=[RACE_IDS[1]], k=5)
    assert {c.app_id for c in mixed} & set(PUZZLE_IDS)
    assert len({c.app_id for c in mixed}) == 5


def test_genre_rotation_before_first_like(fresh):
    first = fresh.next(genres=["race", "puzzles"])[0].app_id
    second = fresh.next(genres=["race", "puzzles"], shown=[first], disliked=[first])[0].app_id
    assert first in RACE_IDS and second in PUZZLE_IDS
    fresh.rotate_genres = False
    fresh.diversity = 0
    assert fresh.next(genres=["race", "puzzles"], shown=[first], disliked=[first])[0].app_id in RACE_IDS + PUZZLE_IDS


def test_developer_penalty_avoids_same_developer_in_a_row(fresh):
    fresh.diversity = 0
    fresh.developer_penalty = 10
    shown = [RACE_IDS[0]]
    for _ in range(5):
        card = fresh.next(liked=[RACE_IDS[0]], shown=shown)[0]
        prev = fresh.games[fresh.row[shown[-1]]]["developer_id"]
        assert fresh.games[fresh.row[card.app_id]]["developer_id"] != prev
        shown.append(card.app_id)


def test_baseline_is_not_diversified(fresh):
    fresh.diversity = 5
    a = [c.app_id for c in fresh.next(k=5, personal=False)]
    fresh.diversity = 0
    assert a == [c.app_id for c in fresh.next(k=5, personal=False)]
