"""Разбор ответов API Яндекс Игр в строки БД. Чистые функции без I/O."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

PLAY_URL = "https://yandex.ru/games/app/{app_id}"
COVER_SIZE = "pjpg464x261"
ICON_SIZE = "pjpg256x256"
UGC_GAME_PREFIX = "ygs"  # остальные Soft-объекты (ruw..., enw...) не с Яндекс Игр


@dataclass(frozen=True)
class GameBrief:
    app_id: int
    slug: str
    title: str
    developer_id: int | None
    developer_name: str | None
    rating: float | None
    rating_count: int | None
    gq_rating: int | None
    age_rating: str | None
    cover_url: str | None
    icon_url: str | None
    play_url: str


@dataclass(frozen=True)
class GameDetails:
    brief: GameBrief
    description: str
    instruction: str
    seo_description: str
    game_url: str | None
    score_1: int
    score_2: int
    score_3: int
    score_4: int
    score_5: int
    first_published: str | None
    languages: str
    has_leaderboards: bool
    has_purchases: bool
    raw: str


@dataclass(frozen=True)
class CatalogGame:
    brief: GameBrief
    category_ids: tuple[int, ...]
    tag_ids: tuple[int, ...]
    catalog_rank: int  # позиция в разделе «Все игры», с 1


@dataclass(frozen=True)
class Category:
    category_id: int
    name: str
    title: str


@dataclass(frozen=True)
class Tag:
    tag_id: int
    title: str
    slug: str
    games_count: int | None


@dataclass(frozen=True)
class UgcAuthor:
    author_id: str
    gamer_level: int | None
    reviews_count: int | None


@dataclass(frozen=True)
class UgcReview:
    review_id: str
    app_id: int
    author_id: str | None  # None у анонимных отзывов
    rating: int
    text: str
    lang: str | None
    created_at: str
    likes: int
    dislikes: int
    game_title: str | None


@dataclass(frozen=True)
class LeaderboardEntry:
    nickname: str
    rank: int
    score: int


@dataclass(frozen=True)
class PlayerStat:
    registered_at: str | None
    registered_at_approx: bool
    days_on_platform: int | None
    games_played_count: int | None
    total_play_time_minutes: int | None
    play_streak_days: int | None


@dataclass(frozen=True)
class PlayerProfile:
    title: str
    gamer_level: int | None
    status_text: str
    has_custom_avatar: bool
    background_id: str
    frame_id: str


@dataclass(frozen=True)
class ReviewsPage:
    reviews: tuple[UgcReview, ...]
    authors: tuple[UgcAuthor, ...]
    page_size: int  # отзывов в ответе до фильтрации, для пагинации


@dataclass(frozen=True)
class PlayedGame:
    app_id: int
    slug: str
    title: str
    last_played_at: str | None


@dataclass(frozen=True)
class PlayerReview:
    app_id: int
    title: str
    score: int
    text: str
    lang: str | None
    created_at: str | None
    changed_at: str | None


@dataclass(frozen=True)
class UgcAuthorPage:
    soft_reviews_total: int
    gamer_level: int | None
    reviews_count: int | None
    page_size: int  # сколько отзывов вернулось до фильтра по ygs
    reviews: tuple[UgcReview, ...]
    profile_raw: str  # счётчики отзывов по всем разделам и уровни «профессий», JSON


def ms_to_iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat()


def _sized(media: dict[str, Any] | None, size: str) -> str | None:
    prefix = (media or {}).get("prefix-url")
    return prefix + size if prefix else None


def parse_game_brief(item: dict[str, Any]) -> GameBrief:
    developer = item.get("developer") or {}
    media = item.get("media") or {}
    app_id = int(item["appID"])
    return GameBrief(
        app_id=app_id,
        slug=item.get("appSlug") or str(app_id),
        title=item["title"],
        developer_id=developer.get("id"),
        developer_name=developer.get("name"),
        rating=item.get("rating"),
        rating_count=item.get("ratingCount"),
        gq_rating=item.get("gqRating"),
        age_rating=(item.get("features") or {}).get("age_rating"),
        cover_url=_sized(media.get("cover"), COVER_SIZE),
        icon_url=_sized(media.get("icon"), ICON_SIZE),
        play_url=PLAY_URL.format(app_id=app_id),
    )


def parse_catalog_page(payload: dict[str, Any], first_rank: int) -> tuple[list[CatalogGame], int]:
    games = [
        CatalogGame(
            brief=parse_game_brief(item),
            category_ids=tuple(item.get("categoryIDs") or ()),
            tag_ids=tuple(item.get("tagIDs") or ()),
            catalog_rank=first_rank + i,
        )
        for i, item in enumerate(payload.get("items", []))
    ]
    return games, int(payload.get("totalPages") or 0)


def parse_game_details(item: dict[str, Any]) -> GameDetails:
    score = item.get("score") or {}
    features = item.get("features") or {}
    extra = item.get("extraFeatures") or {}
    first_published = item.get("firstPublished")
    return GameDetails(
        brief=parse_game_brief(item),
        description=item.get("description") or "",
        instruction=item.get("instruction") or "",
        seo_description=item.get("seoDescription") or "",
        game_url=item.get("url"),
        score_1=int(score.get("1", 0)),
        score_2=int(score.get("2", 0)),
        score_3=int(score.get("3", 0)),
        score_4=int(score.get("4", 0)),
        score_5=int(score.get("5", 0)),
        first_published=ms_to_iso(first_published * 1000) if first_published else None,
        languages=",".join(features.get("languages") or ()),
        has_leaderboards=bool(extra.get("leaderboards")),
        has_purchases=bool(extra.get("purchases")),
        raw=json.dumps(item, ensure_ascii=False, sort_keys=True),
    )


def parse_tags(payload: dict[str, Any]) -> list[Tag]:
    return [
        Tag(
            tag_id=int(t["id"]),
            title=t["title"],
            slug=t.get("slug") or "",
            games_count=(t.get("info") or {}).get("games_count"),
        )
        for t in payload.get("tags", [])
    ]


_APP_DATA_RE = re.compile(r'<script[^>]*id="__appData__"[^>]*>(.*?)</script>', re.S)


def parse_categories_from_html(html: str) -> list[Category]:
    """Справочник категорий есть только в SSR-состоянии главной страницы."""
    match = _APP_DATA_RE.search(html)
    if not match:
        raise ValueError("__appData__ not found on main page")
    raw = match.group(1).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    mapping = json.loads(raw).get("categoryDataMappedByID") or {}
    return [
        Category(category_id=int(cid), name=c.get("name") or "", title=c.get("title") or "")
        for cid, c in mapping.items()
    ]


def _ugc_app_id(object_id: str) -> int | None:
    if not object_id.startswith(UGC_GAME_PREFIX):
        return None
    tail = object_id[len(UGC_GAME_PREFIX) :]
    return int(tail) if tail.isdigit() else None


def _ugc_review(view: dict[str, Any], app_id: int, author_id: str | None) -> UgcReview:
    reactions = view.get("reactions") or {}
    return UgcReview(
        review_id=view["id"],
        app_id=app_id,
        author_id=author_id,
        rating=int(view["rating"]["val"]),
        text=view.get("text") or "",
        lang=view.get("textLanguage"),
        created_at=ms_to_iso(view["time"]) or "",
        likes=int(reactions.get("likesCount", 0)),
        dislikes=int(reactions.get("dislikesCount", 0)),
        game_title=(view.get("object") or {}).get("title"),
    )


def parse_game_reviews(payload: dict[str, Any], app_id: int) -> ReviewsPage:
    """Страница ugcpub/digest по одной игре."""
    reviews: list[UgcReview] = []
    authors: dict[str, UgcAuthor] = {}
    views = [v for v in (payload.get("view") or {}).get("views", []) if v.get("type") == "/ugc/review"]
    for view in views:
        if not (view.get("rating") or {}).get("val"):
            continue
        author = view.get("author") or {}
        author_id = author.get("publicId")
        if author_id:
            authors[author_id] = UgcAuthor(
                author_id=author_id,
                gamer_level=author.get("professionLevelNum"),
                reviews_count=author.get("reviewsCount"),
            )
        reviews.append(_ugc_review(view, app_id, author_id))
    return ReviewsPage(tuple(reviews), tuple(authors.values()), len(views))


def _gamer_level(career: dict[str, Any] | None) -> int | None:
    for profession in (career or {}).get("professions", []):
        if profession.get("id") == "UGC_GAMER":
            return profession.get("level")
    return None


def parse_ugc_author_page(payload: dict[str, Any], author_id: str) -> UgcAuthorPage:
    views = (payload.get("view") or {}).get("views") or []
    reviews = []
    for view in views:
        app_id = _ugc_app_id((view.get("object") or {}).get("id", ""))
        if app_id is None or not (view.get("rating") or {}).get("val"):
            continue
        reviews.append(_ugc_review(view, app_id, author_id))
    counters = payload.get("feedbackCounters") or {}
    return UgcAuthorPage(
        soft_reviews_total=int(counters.get("softReviews", 0)),
        gamer_level=_gamer_level(payload.get("career")),
        reviews_count=(payload.get("userInfo") or {}).get("reviewsCount"),
        page_size=len(views),
        reviews=tuple(reviews),
        profile_raw=json.dumps(
            {
                "feedbackCounters": counters,
                "professions": {
                    p["id"]: p.get("level") for p in (payload.get("career") or {}).get("professions", []) if "id" in p
                },
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
    )


def parse_leaderboard_names(payload: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (b["name"], (b.get("title") or {}).get("ru") or (b.get("title") or {}).get("en") or "")
        for b in payload.get("leaderboards", [])
    ]


def parse_leaderboard(payload: dict[str, Any]) -> list[LeaderboardEntry]:
    entries = []
    for e in payload.get("entries", []):
        profile = (e.get("player") or {}).get("profile") or {}
        if not profile.get("isPublic") or not profile.get("nickname"):
            continue  # у скрытых профилей нет ключа для связи
        entries.append(LeaderboardEntry(nickname=profile["nickname"], rank=int(e["rank"]), score=int(e["score"])))
    return entries


def parse_similar_games(payload: dict[str, Any]) -> list[GameBrief]:
    return [parse_game_brief(item) for item in payload.get("games", [])]


_LEVEL_RE = re.compile(r"(\d+)")


def parse_player_profile(payload: dict[str, Any]) -> PlayerProfile:
    title = payload.get("title") or ""
    level = _LEVEL_RE.search(title)
    return PlayerProfile(
        title=title,
        gamer_level=int(level.group(1)) if level else None,
        status_text=payload.get("statusText") or "",
        has_custom_avatar=bool(payload.get("avatarId")),
        background_id=payload.get("backgroundId") or "",
        frame_id=payload.get("frameId") or "",
    )


def parse_player_stat(payload: dict[str, Any]) -> PlayerStat:
    return PlayerStat(
        registered_at=payload.get("registeredAt"),
        registered_at_approx=bool(payload.get("registeredAtIsApproximate")),
        days_on_platform=payload.get("daysOnPlatform"),
        games_played_count=payload.get("gamesPlayedCount"),
        total_play_time_minutes=payload.get("totalPlayTimeMinutes"),
        play_streak_days=payload.get("playStreakDays"),
    )


def parse_played_games(payload: dict[str, Any]) -> tuple[list[PlayedGame], bool]:
    games = [
        PlayedGame(
            app_id=int(g["appId"]),
            slug=g.get("appSlug") or str(g["appId"]),
            title=g.get("title") or "",
            last_played_at=g.get("lastChanged"),
        )
        for g in payload.get("games", [])
    ]
    return games, bool(payload.get("hasNext"))


def parse_player_reviews(payload: dict[str, Any]) -> tuple[list[PlayerReview], bool]:
    reviews = [
        PlayerReview(
            app_id=int(r["appId"]),
            title=r.get("title") or "",
            score=int(r["score"]),
            text=r.get("text") or "",
            lang=r.get("lang"),
            created_at=r.get("createdAt"),
            changed_at=r.get("changedAt"),
        )
        for r in payload.get("reviews", [])
        if r.get("score")
    ]
    return reviews, bool(payload.get("hasNext"))
