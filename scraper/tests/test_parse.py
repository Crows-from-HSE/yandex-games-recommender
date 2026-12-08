import json
from pathlib import Path

import pytest

from yagames.parse import (
    parse_catalog_page,
    parse_categories_from_html,
    parse_game_details,
    parse_game_reviews,
    parse_leaderboard,
    parse_leaderboard_names,
    parse_played_games,
    parse_player_profile,
    parse_player_reviews,
    parse_player_stat,
    parse_similar_games,
    parse_tags,
    parse_ugc_author_page,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_catalog_page_builds_urls_and_links():
    games, total = parse_catalog_page(load("all_games.json"), first_rank=101)
    assert total == 205
    assert [g.catalog_rank for g in games] == [101, 102]
    kicker, klondike = games
    assert kicker.brief.app_id == 96247
    assert kicker.brief.cover_url == "https://avatars.mds.yandex.net/get-games/1/cover/pjpg464x261"
    assert kicker.brief.play_url == "https://yandex.ru/games/app/96247"
    assert kicker.category_ids == (10, 5)
    assert kicker.tag_ids == (58, 60, 67)
    assert klondike.brief.cover_url is None


def test_game_details():
    d = parse_game_details(load("get_games.json")["games"][0])
    assert d.description.startswith("Вы можете играть")
    assert (d.score_1, d.score_5) == (94, 348)
    assert d.first_published == "2019-03-06T16:43:49+00:00"
    assert d.languages == "ru,en,tr"
    assert d.has_leaderboards and not d.has_purchases
    assert json.loads(d.raw)["appID"] == 96247


def test_game_reviews_skip_summary_and_keep_anonymous_without_author():
    page = parse_game_reviews(load("game_reviews.json"), 457893)
    reviews, authors = page.reviews, page.authors
    assert page.page_size == 3  # отзыв без оценки считается для пагинации, но не сохраняется
    assert [r.review_id for r in reviews] == ["rev-1", "rev-2"]
    assert reviews[0].author_id == "author0001"
    assert reviews[0].rating == 1 and reviews[0].likes == 2
    assert reviews[1].author_id is None
    assert [a.author_id for a in authors] == ["author0001"]
    assert authors[0].gamer_level == 3


def test_ugc_author_page_keeps_only_yandex_games():
    page = parse_ugc_author_page(load("ugc_author_page.json"), "author0001")
    assert page.page_size == 2
    assert [(r.app_id, r.rating) for r in page.reviews] == [(457893, 1)]
    assert page.gamer_level == 3
    assert page.soft_reviews_total == 2
    assert json.loads(page.profile_raw)["professions"] == {"UGC_CITY_EXPERT": 5, "UGC_GAMER": 3}


def test_leaderboard_takes_only_public_profiles():
    entries = parse_leaderboard(load("leaderboard.json"))
    assert [(e.nickname, e.rank, e.score) for e in entries] == [("TestNick1", 1, 9200)]


def test_leaderboard_names_fall_back_to_english_title():
    assert parse_leaderboard_names(load("leaderboards_list.json")) == [
        ("leaderboardfoosball", "Лучшие игроки"),
        ("weekly", "Weekly"),
    ]


def test_similar_games():
    assert [b.app_id for b in parse_similar_games(load("similar_games.json"))] == [98787, 96247]


def test_player_profile():
    profile = parse_player_profile(load("player_profile.json"))
    assert (profile.gamer_level, profile.background_id, profile.has_custom_avatar) == (12, "1000000054", False)
    stat = parse_player_stat(load("player_stat.json"))
    assert stat.games_played_count == 152 and stat.registered_at_approx
    played, has_next = parse_played_games(load("player_played.json"))
    assert [g.app_id for g in played] == [96247, 999001] and not has_next
    reviews, _ = parse_player_reviews(load("player_reviews.json"))
    assert [(r.app_id, r.score) for r in reviews] == [(96247, 5)]


def test_tags_and_categories():
    tags = parse_tags(load("tags.json"))
    assert [(t.tag_id, t.games_count) for t in tags] == [(60, 13417), (58, None)]
    html = (FIXTURES / "main_page.html").read_text(encoding="utf-8")
    cats = {c.category_id: c.name for c in parse_categories_from_html(html)}
    assert cats == {5: "casual", 10: "kids"}


def test_categories_missing_state_is_an_error():
    with pytest.raises(ValueError):
        parse_categories_from_html("<html></html>")
