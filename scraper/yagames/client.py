"""HTTP-клиент к публичным эндпоинтам Яндекс Игр и Яндекс Отзывов."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import Any
from urllib.parse import quote

import aiohttp

log = logging.getLogger(__name__)

CATALOGUE = "https://yandex.ru/games/api/catalogue/v2"
PROFILE = "https://games.yandex.ru/games/api/profile/v2/user"
UGC_USER = "https://reviews.yandex.ru/user"
UGC_DIGEST = "https://yandex.ru/ugcpub/digest"
MAIN_PAGE = "https://yandex.ru/games/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
RETRY_STATUSES = {429, 500, 502, 503, 504}


class HttpStatusError(Exception):
    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"HTTP {status} for {url}")
        self.status = status


class YandexGamesApi:
    def __init__(self, session: aiohttp.ClientSession, concurrency: int, lang: str, max_retries: int = 5) -> None:
        self._session = session
        self._sem = asyncio.Semaphore(concurrency)
        self._lang = lang
        self._max_retries = max_retries
        self.requests = 0  # отправленных запросов, считает индикатор прогресса

    async def _request(
        self, method: str, url: str, *, params: dict[str, Any] | None = None, body: Any = None, want_json: bool = True
    ) -> Any:
        delay = 1.0
        for attempt in range(1, self._max_retries + 1):
            self.requests += 1
            try:
                async with self._sem, self._session.request(method, url, params=params, json=body) as resp:
                    text = await resp.text()
                    if resp.status in RETRY_STATUSES:
                        raise _Retryable(f"status={resp.status}")
                    if resp.status >= 400:
                        raise HttpStatusError(resp.status, str(resp.url))
                    if not want_json:
                        return text
                    try:
                        return json.loads(text)
                    except json.JSONDecodeError as e:
                        # вместо JSON отдают капчу: это сигнал притормозить
                        raise _Retryable(f"non-json body ({text[:60]!r})") from e
            except (TimeoutError, _Retryable, aiohttp.ClientError) as e:
                if attempt == self._max_retries:
                    raise RuntimeError(f"{method} {url} failed after {attempt} attempts: {e}") from e
                log.warning("retry url=%s attempt=%d reason=%s sleep=%.1f", url, attempt, e, delay)
                await asyncio.sleep(delay + random.random())
                delay *= 2
        raise AssertionError("unreachable")

    async def main_page_html(self) -> str:
        return await self._request("GET", MAIN_PAGE, want_json=False)

    async def tags(self) -> dict[str, Any]:
        return await self._request("GET", f"{CATALOGUE}/tags/", params={"lang": self._lang})

    async def all_games(self, page: int, page_size: int = 100) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"{CATALOGUE}/all_games/",
            params={
                "games_count": page_size,
                "lang": self._lang,
                "page_id": page,
                "platform": "desktop",
            },
        )

    async def get_games(self, app_ids: list[int]) -> dict[str, Any]:
        return await self._request(
            "POST", f"{CATALOGUE}/get_games", params={"lang": self._lang}, body={"appIDs": app_ids, "format": "long"}
        )

    async def game_reviews(self, app_id: int, offset: int, limit: int, ranking: str | None) -> dict[str, Any]:
        # catalogue/v2/get_game_reviews отдаёт только 10 последних, digest отдаёт все публичные
        params: dict[str, Any] = {
            "appId": "serp",
            "objectId": f"ygs{app_id}",
            "otype": "Soft",
            "offset": offset,
            "limit": limit,
        }
        if ranking:
            params["ranking"] = ranking
        return await self._request("GET", UGC_DIGEST, params=params)

    async def similar_games(self, app_id: int, count: int) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"{CATALOGUE}/similar_games/",
            params={
                "app_id": app_id,
                "games_count": count,
                "lang": self._lang,
                "platform": "desktop",
            },
        )

    async def player_profile(self, nickname: str) -> dict[str, Any]:
        return await self._request("GET", f"{PROFILE}/{quote(nickname, safe='')}")

    async def leaderboards(self, app_id: int) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"{CATALOGUE}/leaderboards_list",
            params={
                "appId": app_id,
                "includeUser": "false",
                "onlyDefault": "false",
            },
        )

    async def leaderboard(self, app_id: int, name: str) -> dict[str, Any]:
        # без авторизации сервер отдаёт максимум топ-20
        return await self._request(
            "GET",
            f"{CATALOGUE}/leaderboard",
            params={
                "appId": app_id,
                "name": name,
                "includeUser": "false",
                "quantityAround": 0,
                "quantityTop": 20,
            },
        )

    async def player_stat(self, nickname: str) -> dict[str, Any]:
        return await self._request("GET", f"{PROFILE}/{quote(nickname, safe='')}/stat/")

    async def player_played_games(self, nickname: str, page: int) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"{PROFILE}/{quote(nickname, safe='')}/played-games/",
            params={
                "lang": self._lang,
                "page": page,
                "page_size": 100,
            },
        )

    async def player_reviews(self, nickname: str, page: int) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"{PROFILE}/{quote(nickname, safe='')}/reviews/",
            params={
                "lang": self._lang,
                "page": page,
                "page_size": 100,
            },
        )

    async def ugc_game_reviews(self, author_id: str, offset: int, limit: int) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"{UGC_USER}/{quote(author_id, safe='')}",
            params={
                "otype": "Soft",
                "reviewTab": "Soft",
                "limit": limit,
                "offset": offset,
                "json": 1,
            },
        )


class _Retryable(Exception):
    pass


def new_session(timeout_s: float) -> aiohttp.ClientSession:
    return aiohttp.ClientSession(
        headers={"User-Agent": USER_AGENT, "Accept-Language": "ru-RU,ru;q=0.9", "Referer": MAIN_PAGE},
        timeout=aiohttp.ClientTimeout(total=timeout_s),
    )
