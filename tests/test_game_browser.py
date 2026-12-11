"""Окно игры: какие адреса можно открыть, разбор сообщений страницы и прокси мимо VPN."""

import asyncio
import socket

import pytest

from game_browser import direct, rules


@pytest.mark.parametrize(
    "url",
    [
        "https://yandex.ru/games/",
        "https://yandex.ru/games",
        "https://yandex.ru/games/app/272081",
        "https://yandex.ru/games/app/m5-asfalt-8-dikie-shashki-272081?utm_source=x",
        "https://yandex.ru/showcaptcha?retpath=x",
        "about:blank",
    ],
)
def test_allowed_urls(url):
    assert rules.is_allowed(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/",
        "http://yandex.ru/games/",  # без https
        "https://passport.yandex.ru/auth",  # вход в аккаунт — не нужен
        "https://yandex.ru/search/?text=x",
        "https://yandex.ru/gamesX",
        "https://yandex.ru@evil.example/games/",
        "https://yandex.ru:8443/games/",
        "https://evil.example/https://yandex.ru/games/",
        "javascript:alert(1)",
    ],
)
def test_blocked_urls(url):
    assert not rules.is_allowed(url)


def test_app_id_from_url():
    assert rules.app_id_from_url("https://yandex.ru/games/app/272081") == 272081
    assert rules.app_id_from_url("https://yandex.ru/games/app/m5-asfalt-8-dikie-shashki-272081?x=1") == 272081
    assert rules.app_id_from_url("https://yandex.ru/games/") is None
    assert rules.app_id_from_url("https://example.com/games/app/272081") is None
    assert rules.game_url(99195) == "https://yandex.ru/games/app/99195"


def test_parse_commands():
    viewport = (800, 600)
    assert rules.parse({"type": "open", "app_id": 272081}, viewport) == rules.Open(272081)
    assert rules.parse({"type": "mouse", "action": "down", "x": 10, "y": 20, "button": "right"}, viewport) == (
        rules.Mouse("down", 10.0, 20.0, "right")
    )
    assert rules.parse({"type": "key", "action": "up", "code": "ArrowLeft"}, viewport) == rules.Key("up", "ArrowLeft")
    assert rules.parse({"type": "nav", "action": "back"}, viewport) == rules.Nav("back")


def test_parse_clamps_to_window():
    viewport = (800, 600)
    assert rules.parse({"type": "mouse", "action": "move", "x": -5, "y": 9999}, viewport) == (
        rules.Mouse("move", 0.0, 599.0, "left")
    )
    assert rules.parse({"type": "wheel", "x": 1, "y": 1, "dy": 1e9}, viewport).dy == rules.MAX_WHEEL
    assert rules.parse({"type": "resize", "width": 10, "height": 99999}, viewport) == (
        rules.Resize(rules.MIN_WIDTH, rules.MAX_HEIGHT)
    )


@pytest.mark.parametrize(
    "message",
    [
        "open",
        {"type": "goto", "url": "https://example.com/"},  # произвольный адрес открыть нельзя
        {"type": "open", "app_id": "272081"},
        {"type": "open", "app_id": True},
        {"type": "open", "app_id": -1},
        {"type": "mouse", "action": "drag", "x": 1, "y": 1},
        {"type": "mouse", "action": "move", "x": float("nan"), "y": 1},
        {"type": "key", "action": "down", "code": "Key W"},
        {"type": "key", "action": "down", "code": "<script>"},
        {"type": "nav", "action": "forward"},
    ],
)
def test_parse_rejects_bad_messages(message):
    with pytest.raises(rules.BadMessage):
        rules.parse(message, (800, 600))


def test_direct_proxy_connects(monkeypatch):
    """SOCKS5 CONNECT через прокси до локального эхо-сервера (привязку к интерфейсу подменяем)."""
    monkeypatch.setattr(direct, "bind_to_interface", lambda sock, interface: None)
    interface = socket.if_nameindex()[0][1]

    async def scenario() -> tuple[bytes, bytes]:
        async def echo(reader, writer):
            writer.write(await reader.read(100))
            await writer.drain()
            writer.close()

        echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
        echo_port = echo_server.sockets[0].getsockname()[1]
        proxy = await direct.DirectProxy(interface).start()
        proxy_port = int(proxy.url.rsplit(":", 1)[1])
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy_port)
        writer.write(b"\x05\x01\x00")
        greeting = await reader.readexactly(2)
        host = b"localhost"
        writer.write(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + echo_port.to_bytes(2, "big"))
        reply = await reader.readexactly(10)
        writer.write(b"ping")
        answer = await reader.read(100)
        writer.close()
        await proxy.close()
        echo_server.close()
        return greeting + reply[:2], answer

    head, answer = asyncio.run(scenario())
    assert head == b"\x05\x00\x05\x00"
    assert answer == b"ping"


def test_direct_proxy_unknown_interface():
    with pytest.raises(OSError):
        asyncio.run(direct.DirectProxy("no-such-interface0").start())
