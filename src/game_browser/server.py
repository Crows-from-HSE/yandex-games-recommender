"""Сервер окна игры: Chromium открывает страницу игры на Яндексе, картинка идёт в canvas стенда.

Запуск: uv run --group browser uvicorn game_browser.server:app --port 8090

Каждое WebSocket-подключение — новый чистый профиль Chromium: без аккаунта, без кук браузера
игрока, без истории. Профиль удаляется, когда игрок отключился. Протокол — docs/game-window.md.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import time
from collections.abc import Coroutine
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from playwright.async_api import Browser, BrowserContext, CDPSession, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from . import rules
from .direct import DirectProxy

log = logging.getLogger("game_browser")

MAX_SESSIONS = int(os.environ.get("BROWSER_MAX_SESSIONS", "3"))
IDLE_SECONDS = float(os.environ.get("BROWSER_IDLE_SECONDS", "600"))
MAX_FPS = float(os.environ.get("BROWSER_MAX_FPS", "25"))
JPEG_QUALITY = int(os.environ.get("BROWSER_JPEG_QUALITY", "60"))
HEADLESS = os.environ.get("BROWSER_HEADLESS", "1") != "0"
# Ноутбук с VPN в режиме TUN: Chromium окна игры ходит к Яндексу мимо VPN через этот интерфейс (en0).
DIRECT_INTERFACE = os.environ.get("BROWSER_DIRECT_INTERFACE", "").strip()
ORIGINS = {
    o.strip()
    for o in os.environ.get(
        "BROWSER_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"
    ).split(",")
    if o.strip()
}
DEFAULT_VIEWPORT = (1280, 720)

CHROMIUM_ARGS = [
    "--mute-audio",  # звук не передаём, незачем тратить на него процессор
    "--autoplay-policy=no-user-gesture-required",
    "--enable-unsafe-swiftshader",  # WebGL программно, если на сервере нет видеокарты
    "--disable-dev-shm-usage",  # в Docker /dev/shm маленький
]


class Pool:
    """Один Chromium на сервер, у каждой сессии — свой изолированный контекст."""

    def __init__(self) -> None:
        self.playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.direct: DirectProxy | None = None
        self.active = 0
        self._lock = asyncio.Lock()

    async def get(self) -> Browser:
        async with self._lock:
            if self.browser is None or not self.browser.is_connected():
                if self.playwright is None:
                    self.playwright = await async_playwright().start()
                if DIRECT_INTERFACE and self.direct is None:
                    self.direct = await DirectProxy(DIRECT_INTERFACE).start()
                    log.warning("окно игры ходит в сеть мимо VPN через %s", DIRECT_INTERFACE)
                # headless shell, а не новый headless-режим: в новом кадры screencast на 87 px ниже окна.
                self.browser = await self.playwright.chromium.launch(
                    headless=HEADLESS,
                    args=CHROMIUM_ARGS,
                    proxy={"server": self.direct.url} if self.direct else None,
                )
            return self.browser

    async def close(self) -> None:
        with contextlib.suppress(PlaywrightError):
            if self.browser is not None:
                await self.browser.close()
        if self.playwright is not None:
            await self.playwright.stop()
        if self.direct is not None:
            await self.direct.close()


pool = Pool()


class Session:
    """Одно окно игры: страница Chromium, стрим кадров и ввод игрока."""

    def __init__(self, ws: WebSocket, context: BrowserContext, page: Page, cdp: CDPSession) -> None:
        self.ws = ws
        self.context = context
        self.page = page
        self.cdp = cdp
        self.viewport = DEFAULT_VIEWPORT
        self.main_frame_id = ""
        self.frames: asyncio.Queue[tuple[bytes, int]] = asyncio.Queue(maxsize=2)
        self.last_input = time.monotonic()
        self.ended = asyncio.Event()
        self._send_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()

    @classmethod
    async def create(cls, ws: WebSocket, browser: Browser) -> Session:
        width, height = DEFAULT_VIEWPORT
        context = await browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=1,
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            accept_downloads=False,
        )
        try:
            page = await context.new_page()
            cdp = await context.new_cdp_session(page)
            session = cls(ws, context, page, cdp)
            await session._attach()
        except BaseException:
            with contextlib.suppress(PlaywrightError):
                await context.close()  # профиль не должен пережить неудачный запуск
            raise
        return session

    async def _attach(self) -> None:
        tree = await self.cdp.send("Page.getFrameTree")
        self.main_frame_id = tree["frameTree"]["frame"]["id"]
        self.page.on(
            "framenavigated", lambda frame: self._spawn(self.send_state()) if frame == self.page.main_frame else None
        )
        self.page.on("load", lambda _: self._spawn(self.send_state()))
        self.page.on("crash", lambda _: self._spawn(self.fail("crashed", "Страница игры упала, откройте её снова")))
        self.context.on("page", lambda popup: self._spawn(self.handle_popup(popup)))
        # Переходы главного окна проверяем до запроса: за пределы Яндекс Игр окно не уходит.
        self.cdp.on("Fetch.requestPaused", lambda event: self._spawn(self.check_navigation(event)))
        await self.cdp.send("Fetch.enable", {"patterns": [{"resourceType": "Document", "requestStage": "Request"}]})
        self.cdp.on("Page.screencastFrame", self.on_frame)
        await self.start_screencast()

    def _spawn(self, coro: Coroutine[Any, Any, Any]) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run(self) -> None:
        await self.send_json({"type": "ready", "viewport": self._viewport_json(), "idle_seconds": IDLE_SECONDS})
        workers = [
            asyncio.create_task(self.receive_loop()),
            asyncio.create_task(self.pump_frames()),
            asyncio.create_task(self.watch_idle()),
            asyncio.create_task(self.ended.wait()),
        ]
        try:
            await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in [*workers, *self._tasks]:
                task.cancel()
            with contextlib.suppress(PlaywrightError):
                await self.context.close()

    # --- ввод игрока ---

    async def receive_loop(self) -> None:
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                raw = await self.ws.receive_text()
                try:
                    command = rules.parse(json.loads(raw), self.viewport)
                except (json.JSONDecodeError, rules.BadMessage) as error:
                    await self.send_json({"type": "error", "code": "bad_message", "message": str(error)})
                    continue
                self.last_input = time.monotonic()
                try:
                    await self.handle(command)
                except PlaywrightError as error:
                    log.info("команда %s не выполнена: %s", command, error)

    async def handle(self, command: rules.Command) -> None:
        mouse, keyboard = self.page.mouse, self.page.keyboard
        match command:
            case rules.Open(app_id):
                await self.open(app_id)
            case rules.Resize(width, height):
                await self.resize(width, height)
            case rules.Mouse("move", x, y, _):
                await mouse.move(x, y)
            case rules.Mouse("down", x, y, button):
                await mouse.move(x, y)
                await mouse.down(button=button)
            case rules.Mouse("up", x, y, button):
                await mouse.move(x, y)
                await mouse.up(button=button)
            case rules.Wheel(x, y, dx, dy):
                await mouse.move(x, y)
                await mouse.wheel(dx, dy)
            case rules.Key("down", code):
                await keyboard.down(code)
            case rules.Key("up", code):
                await keyboard.up(code)
            case rules.Nav("back"):
                await self.page.go_back(wait_until="commit", timeout=15_000)
            case rules.Nav("reload"):
                await self.page.reload(wait_until="commit", timeout=15_000)

    async def open(self, app_id: int) -> None:
        await self.page.goto(rules.game_url(app_id), wait_until="commit", timeout=20_000)

    async def resize(self, width: int, height: int) -> None:
        if (width, height) == self.viewport:
            return
        self.viewport = (width, height)
        # screencast перезапускать не нужно: кадры сами приходят в новом размере окна
        await self.page.set_viewport_size({"width": width, "height": height})
        await self.send_state()

    # --- переходы и новые окна ---

    async def check_navigation(self, event: dict[str, Any]) -> None:
        request_id, url = event["requestId"], event["request"]["url"]
        with contextlib.suppress(PlaywrightError):
            if event.get("frameId") != self.main_frame_id or rules.is_allowed(url):
                await self.cdp.send("Fetch.continueRequest", {"requestId": request_id})
                return
            # Ответ 204 на переход — браузер остаётся на текущей странице.
            await self.cdp.send("Fetch.fulfillRequest", {"requestId": request_id, "responseCode": 204})
            await self.send_json({"type": "blocked", "url": url})

    async def handle_popup(self, popup: Page) -> None:
        """Новое окно (ссылка, реклама): игру открываем в нашем окне, остальное предлагаем игроку."""
        url = popup.url
        with contextlib.suppress(PlaywrightError):
            # ждём конца редиректов, чтобы отдать игроку конечный адрес, а не промежуточный
            await popup.wait_for_load_state("domcontentloaded", timeout=8_000)
            url = popup.url
        with contextlib.suppress(PlaywrightError):
            await popup.close()
        app_id = rules.app_id_from_url(url)
        if app_id is not None:
            with contextlib.suppress(PlaywrightError):
                await self.open(app_id)
        elif url.startswith(("https://", "http://")):
            await self.send_json({"type": "popup", "url": url})

    # --- кадры ---

    async def start_screencast(self) -> None:
        # maxWidth/maxHeight — только верхняя граница: окно меньше неё приходит 1:1
        await self.cdp.send(
            "Page.startScreencast",
            {"format": "jpeg", "quality": JPEG_QUALITY, "maxWidth": rules.MAX_WIDTH, "maxHeight": rules.MAX_HEIGHT},
        )

    def on_frame(self, event: dict[str, Any]) -> None:
        frame = (base64.b64decode(event["data"]), event["sessionId"])
        try:
            self.frames.put_nowait(frame)
        except asyncio.QueueFull:
            self._spawn(self.ack(frame[1]))  # не успеваем отправлять — пропускаем кадр

    async def pump_frames(self) -> None:
        interval = 1.0 / MAX_FPS
        while True:
            data, frame_session = await self.frames.get()
            started = time.monotonic()
            try:
                async with self._send_lock:
                    await self.ws.send_bytes(data)
            except (WebSocketDisconnect, RuntimeError):
                return  # игрок отключился
            # подтверждение Chromium — сигнал «можно следующий кадр»: так держим не больше MAX_FPS
            await asyncio.sleep(max(0.0, interval - (time.monotonic() - started)))
            await self.ack(frame_session)

    async def ack(self, frame_session: int) -> None:
        with contextlib.suppress(PlaywrightError):
            await self.cdp.send("Page.screencastFrameAck", {"sessionId": frame_session})

    # --- служебное ---

    async def watch_idle(self) -> None:
        while True:
            left = IDLE_SECONDS - (time.monotonic() - self.last_input)
            if left <= 0:
                await self.send_json({"type": "closed", "reason": "idle"})
                return
            await asyncio.sleep(min(left, 30.0))

    async def fail(self, code: str, message: str) -> None:
        await self.send_json({"type": "error", "code": code, "message": message})
        self.ended.set()

    async def send_state(self) -> None:
        url = self.page.url
        title = ""
        with contextlib.suppress(PlaywrightError):
            title = await self.page.title()
        await self.send_json(
            {
                "type": "state",
                "url": url,
                "app_id": rules.app_id_from_url(url),
                "title": title,
                "viewport": self._viewport_json(),
            }
        )

    async def send_json(self, payload: dict[str, Any]) -> None:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            async with self._send_lock:
                await self.ws.send_text(json.dumps(payload, ensure_ascii=False))

    def _viewport_json(self) -> dict[str, int]:
        return {"width": self.viewport[0], "height": self.viewport[1]}


def origin_allowed(origin: str | None) -> bool:
    return "*" in ORIGINS or origin in ORIGINS


@asynccontextmanager
async def lifespan(_: FastAPI):
    await pool.get()  # Chromium запускается сразу: если его нет, сервер не стартует
    yield
    await pool.close()


app = FastAPI(title="Окно Яндекс Игр", lifespan=lifespan)


@app.get("/browser/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "sessions": pool.active, "max_sessions": MAX_SESSIONS}


@app.websocket("/browser/ws")
async def browser_ws(ws: WebSocket) -> None:
    if not origin_allowed(ws.headers.get("origin")):
        await ws.close(code=1008)  # чужой сайт не может встроить наше окно
        return
    await ws.accept()
    if pool.active >= MAX_SESSIONS:
        await ws.send_text(
            json.dumps({"type": "error", "code": "busy", "message": "Все окна заняты, попробуйте через минуту"})
        )
        await ws.close(code=1013)
        return
    pool.active += 1
    try:
        session = await Session.create(ws, await pool.get())
        await session.run()
    except PlaywrightError as error:
        log.warning("сессия упала: %s", error)
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await ws.send_text(json.dumps({"type": "error", "code": "browser", "message": "Окно игры не запустилось"}))
    finally:
        pool.active -= 1
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await ws.close()
