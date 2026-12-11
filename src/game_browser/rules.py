"""Правила окна игры: какие адреса можно открыть и как разобрать сообщения страницы.

Адресной строки нет: игрок открывает игру только по `app_id`, а переходы главной страницы
за пределы Яндекс Игр не выполняются. Так окно остаётся окном игры, а не открытым браузером
на нашем сервере.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

GAMES_HOST = "yandex.ru"
# /games — каталог и страницы игр; капчу Яндекса, если она появится, решает сам игрок.
ALLOWED_PATHS = ("/games", "/showcaptcha", "/checkcaptcha")

MIN_WIDTH, MAX_WIDTH = 320, 1920
MIN_HEIGHT, MAX_HEIGHT = 240, 1080
MAX_APP_ID = 10**9
MAX_WHEEL = 2000.0
BUTTONS = ("left", "middle", "right")

_APP_PATH = re.compile(r"^/games/app/(?:[^/]*-)?(\d{1,9})/?$")
_KEY_CODE = re.compile(r"^[A-Za-z0-9]{1,24}$")


class BadMessage(ValueError):
    """Сообщение от страницы не по протоколу."""


@dataclass(frozen=True)
class Open:
    app_id: int


@dataclass(frozen=True)
class Resize:
    width: int
    height: int


@dataclass(frozen=True)
class Mouse:
    action: str  # move | down | up
    x: float
    y: float
    button: str


@dataclass(frozen=True)
class Wheel:
    x: float
    y: float
    dx: float
    dy: float


@dataclass(frozen=True)
class Key:
    action: str  # down | up
    code: str  # KeyboardEvent.code: KeyW, Space, ArrowLeft…


@dataclass(frozen=True)
class Nav:
    action: str  # back | reload


Command = Open | Resize | Mouse | Wheel | Key | Nav


def game_url(app_id: int) -> str:
    return f"https://{GAMES_HOST}/games/app/{app_id}"


def is_allowed(url: str) -> bool:
    """Можно ли открыть адрес в главном окне: только страницы Яндекс Игр по https."""
    if url == "about:blank":
        return True
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != GAMES_HOST or parts.port is not None or parts.username:
        return False
    return any(parts.path == p or parts.path.startswith(p + "/") for p in ALLOWED_PATHS)


def app_id_from_url(url: str) -> int | None:
    """`app_id` игры из адреса страницы игры: /games/app/272081 и /games/app/nazvanie-272081."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != GAMES_HOST:
        return None
    match = _APP_PATH.match(parts.path)
    return int(match.group(1)) if match else None


def clamp_viewport(width: object, height: object) -> tuple[int, int]:
    w, h = _number(width, "width"), _number(height, "height")
    return int(min(max(w, MIN_WIDTH), MAX_WIDTH)), int(min(max(h, MIN_HEIGHT), MAX_HEIGHT))


def parse(message: object, viewport: tuple[int, int]) -> Command:
    """Разобрать сообщение страницы. Координаты прижимаются к окну, неизвестное — BadMessage."""
    if not isinstance(message, dict):
        raise BadMessage("ожидался JSON-объект")
    kind = message.get("type")
    width, height = viewport
    if kind == "open":
        app_id = message.get("app_id")
        if isinstance(app_id, bool) or not isinstance(app_id, int) or not 0 < app_id < MAX_APP_ID:
            raise BadMessage("app_id — целое положительное число")
        return Open(app_id)
    if kind == "resize":
        return Resize(*clamp_viewport(message.get("width"), message.get("height")))
    if kind == "mouse":
        action = _choice(message.get("action"), ("move", "down", "up"), "action")
        button = _choice(message.get("button", "left"), BUTTONS, "button")
        x, y = _point(message, width, height)
        return Mouse(action, x, y, button)
    if kind == "wheel":
        x, y = _point(message, width, height)
        dx = _limit(_number(message.get("dx", 0), "dx"), MAX_WHEEL)
        dy = _limit(_number(message.get("dy", 0), "dy"), MAX_WHEEL)
        return Wheel(x, y, dx, dy)
    if kind == "key":
        action = _choice(message.get("action"), ("down", "up"), "action")
        code = message.get("code")
        if not isinstance(code, str) or not _KEY_CODE.match(code):
            raise BadMessage("code — KeyboardEvent.code, например KeyW или ArrowLeft")
        return Key(action, code)
    if kind == "nav":
        return Nav(_choice(message.get("action"), ("back", "reload"), "action"))
    raise BadMessage(f"неизвестный тип сообщения: {kind!r}")


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise BadMessage(f"{name} — число")
    return float(value)


def _limit(value: float, bound: float) -> float:
    return min(max(value, -bound), bound)


def _choice(value: object, options: tuple[str, ...], name: str) -> str:
    if value not in options:
        raise BadMessage(f"{name} — одно из {', '.join(options)}")
    return str(value)


def _point(message: dict, width: int, height: int) -> tuple[float, float]:
    x = min(max(_number(message.get("x"), "x"), 0.0), width - 1.0)
    y = min(max(_number(message.get("y"), "y"), 0.0), height - 1.0)
    return x, y
