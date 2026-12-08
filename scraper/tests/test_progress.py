import time

import pytest

from yagames import db
from yagames.progress import (
    CATALOG_REQUESTS,
    PLAN,
    PRIOR,
    PRIOR_AUTHORS,
    PRIOR_PLAYERS,
    Monitor,
    _bar,
    _duration,
)

PRIOR_PLAYERS_WORK = PRIOR_PLAYERS * PRIOR["players"]
PRIOR_UGC_WORK = PRIOR_AUTHORS * PRIOR["ugc_authors"]


class Api:
    requests = 0


@pytest.fixture
def setup(tmp_path):
    conn = db.connect(tmp_path / "t.sqlite")
    monitor = Monitor(Api(), conn, PLAN)
    yield monitor, conn
    conn.close()


def test_status_formats():
    assert [_duration(s) for s in (45, 12 * 60 + 5, 3 * 3600 + 120, 50 * 3600)] == [
        "45 с",
        "12 мин",
        "3 ч 02 мин",
        "2 д 2 ч",
    ]
    assert _bar(0) == "[" + "-" * 20 + "]"
    assert _bar(0.25) == "[" + "#" * 5 + "-" * 15 + "]"
    assert _bar(3) == "[" + "#" * 20 + "]"


def test_work_nobody_measured_yet_is_taken_from_priors(setup):
    monitor, _ = setup
    assert monitor.remaining() == CATALOG_REQUESTS + PRIOR_PLAYERS_WORK + PRIOR_UGC_WORK
    fraction, text = monitor.status(time.monotonic())
    assert fraction == 0
    assert text == "  0%  осталось —  0.0 зап/с"


def test_current_part_counts_requests_of_unsaved_chunk(setup):
    monitor, _ = setup
    api = monitor.api
    api.requests = 3
    monitor.begin(0)
    monitor.update("catalog", 0, 204, 0)
    api.requests = 103  # первый кусок скачан наполовину, в базу ещё не записан
    assert monitor._done(0) == 100
    left = 104 + PRIOR_PLAYERS_WORK + PRIOR_UGC_WORK
    assert monitor.remaining() == pytest.approx(left)
    assert monitor.status(time.monotonic())[0] == pytest.approx(103 / (103 + left))


def test_waiting_counts_come_from_db(setup):
    monitor, conn = setup
    for app_id in range(1, 6):
        conn.execute(
            "INSERT INTO games (app_id, slug, title, play_url, in_catalog) VALUES (?, 's', 't', 'u', 1)",
            (app_id,),
        )
    conn.commit()
    # details в плане трижды: после каталога, после игроков и после ugc, по одной пачке на каждый
    assert monitor.remaining() == (
        CATALOG_REQUESTS + 1 + 5 * PRIOR["game_reviews"] + 5 + PRIOR_PLAYERS_WORK + 1 + PRIOR_UGC_WORK + 1
    )


def test_stubs_from_reviews_get_their_details():
    assert [p.stage for p in PLAN[-2:]] == ["ugc", "details"]


def test_two_part_stage_keeps_counts_and_failures(setup):
    monitor, conn = setup
    monitor.begin(4)
    monitor.update("leaderboards_list", 0, 10, 0)
    monitor.update("leaderboards_list", 10, 10, 3)
    assert (monitor.pos, monitor.done(), monitor.failed()) == (4, 10, 3)
    monitor.update("leaderboards", 0, 4, 0)
    assert monitor.pos == 5
    monitor.update("leaderboards", 4, 4, 0)
    assert (monitor.done(), monitor.failed()) == (14, 3)

    conn.execute("INSERT INTO players (nickname) VALUES ('a'), ('b')")
    conn.commit()
    monitor.begin(6)  # игроки: после лидербордов и отзывов их число известно, ориентиры не нужны
    assert (monitor.pos, monitor.done(), monitor.failed()) == (6, 0, 0)
    assert monitor.remaining() == pytest.approx(2 * PRIOR["players"])
