import json
from pathlib import Path

import pytest

from yagames import db
from yagames.parse import (
    parse_catalog_page,
    parse_game_details,
    parse_game_reviews,
    parse_leaderboard,
    parse_played_games,
    parse_player_profile,
    parse_player_reviews,
    parse_player_stat,
    parse_similar_games,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.sqlite")
    yield c
    c.close()


def fill(conn):
    """Полный цикл записи по фикстурам, как его делают этапы пайплайна."""
    games, _ = parse_catalog_page(load("all_games.json"), first_rank=1)
    db.save_catalog_games(conn, games)
    db.save_game_details(conn, parse_game_details(load("get_games.json")["games"][0]))
    page = parse_game_reviews(load("game_reviews.json"), 457893)
    db.save_ugc_reviews(conn, page.reviews, page.authors)
    db.save_similar_games(conn, 96247, parse_similar_games(load("similar_games.json")))
    db.save_leaderboards(conn, 96247, [("leaderboardfoosball", "Лучшие игроки")])
    db.save_leaderboard_entries(conn, 96247, "leaderboardfoosball", parse_leaderboard(load("leaderboard.json")))
    db.save_player(
        conn,
        "TestNick1",
        parse_player_profile(load("player_profile.json")),
        parse_player_stat(load("player_stat.json")),
        parse_played_games(load("player_played.json"))[0],
        parse_player_reviews(load("player_reviews.json"))[0],
    )
    conn.commit()


def snapshot(conn):
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")]
    return {t: sorted(map(repr, conn.execute(f"SELECT * FROM {t}").fetchall())) for t in tables}


def strip_time(snap):
    # fetched_at-поля меняются между прогонами, остальное должно совпасть
    return {t: [r for r in rows if "+00:00'" not in r] for t, rows in snap.items()}


def test_rerun_gives_same_state(conn):
    fill(conn)
    first = strip_time(snapshot(conn))
    fill(conn)
    assert strip_time(snapshot(conn)) == first


def test_interactions_link_users_and_games(conn):
    fill(conn)
    rows = conn.execute(
        "SELECT user_key, app_id, kind, value FROM interactions ORDER BY user_key, kind, app_id"
    ).fetchall()
    assert rows == [
        ("p:TestNick1", 96247, "leaderboard", 1),
        ("p:TestNick1", 96247, "played", None),
        ("p:TestNick1", 999001, "played", None),
        ("p:TestNick1", 96247, "rating", 5),
        ("u:author0001", 457893, "rating", 1),
    ]


def test_game_from_profile_gets_stub_and_details_keep_catalog_flag(conn):
    fill(conn)
    stub = conn.execute("SELECT title, in_catalog, details_status FROM games WHERE app_id=999001").fetchone()
    assert stub == ("Игра не из каталога", 0, None)
    kicker = conn.execute(
        "SELECT in_catalog, details_status, has_leaderboards FROM games WHERE app_id=96247"
    ).fetchone()
    assert kicker == (1, "ok", 1)


def test_similar_games_skip_self_and_add_stub(conn):
    fill(conn)
    assert conn.execute("SELECT similar_app_id, position FROM similar_games WHERE app_id=96247").fetchall() == [
        (98787, 1),
    ]
    assert conn.execute("SELECT title, in_catalog FROM games WHERE app_id=98787").fetchone() == ("Клуб LiveGames", 0)


def test_catalog_relinks_tags(conn):
    fill(conn)
    games, _ = parse_catalog_page(load("all_games.json"), first_rank=1)
    kicker = games[0]
    changed = type(kicker)(brief=kicker.brief, category_ids=(5,), tag_ids=(60,), catalog_rank=1)
    db.save_catalog_games(conn, [changed])
    assert conn.execute("SELECT tag_id FROM game_tags WHERE app_id=96247").fetchall() == [(60,)]
    assert conn.execute("SELECT category_id FROM game_categories WHERE app_id=96247").fetchall() == [(5,)]
