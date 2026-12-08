"""Прогон всех этапов за один запуск с живой строкой прогресса: процент, скорость и остаток времени.

Работа считается в запросах: это единственная сопоставимая единица между этапами. Процент и остаток —
оценка, которая сходится по ходу прогона: у текущего этапа запросов на элемент измеряется по факту,
для остальных берётся ориентир и число ожидающих записей в базе.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import sqlite3
import stat
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from . import pipeline
from .client import YandexGamesApi
from .pipeline import CHUNK, STAGES, Settings, export_csv

log = logging.getLogger(__name__)

PASSES = 3  # попыток на этап: этап берёт только необработанное, так что повтор докачивает сбои
RETRY_PAUSE = 30.0  # секунд между попытками
TICK = 1.0  # секунд между обновлениями строки статуса
STATUS_EVERY = 30.0  # секунд между строками статуса, если консоль не умеет перерисовку
SPEED_WINDOW = 60.0  # секунд для текущей скорости
COUNTS_EVERY = 10.0  # секунд между подсчётами ожидающих записей
MEASURE_AFTER = 1000  # готовых элементов, за которые замер полностью вытесняет ориентир
BAR = 20  # ширина полосы прогресса
PRIOR_PLAYERS = 50_000  # игроки становятся известны только из лидербордов
PRIOR_AUTHORS = 300_000  # авторы отзывов — из этапа reviews
CATALOG_REQUESTS = 206  # главная страница, теги и около 205 страниц каталога
BOARDS_PER_GAME = 1.5


@dataclass(frozen=True)
class Part:
    stage: str
    label: str


# Одна запись — один вызов _process; у leaderboards и details по две части
PLAN_ALL = (
    Part("catalog", "catalog"),
    Part("details", "details"),
    Part("reviews", "game_reviews"),
    Part("similar", "similar"),
    Part("leaderboards", "leaderboards_list"),
    Part("leaderboards", "leaderboards"),
    Part("players", "players"),
    Part("details", "details"),
)
# ugc заводит заглушки игр, встретившихся только в отзывах, поэтому за ним ещё один проход details
PLAN = (*PLAN_ALL, Part("ugc", "ugc_authors"), Part("details", "details"))

# Запросов на элемент, пока не накопился замер
PRIOR = {
    "catalog": 1.0,
    "details": 1.0,
    "game_reviews": 3.0,
    "similar": 1.0,
    "leaderboards_list": 1.0,
    "leaderboards": 1.0,
    "players": 4.05,
    "ugc_authors": 1.1,
}

# Сколько элементов ждут очереди; условия те же, что в выборе необработанных записей в pipeline
PENDING = {
    "details": "SELECT (COUNT(*) + 99) / 100 FROM games WHERE details_status IS NULL",
    "game_reviews": "SELECT COUNT(*) FROM games WHERE in_catalog=1 AND reviews_fetched_at IS NULL",
    "similar": "SELECT COUNT(*) FROM games WHERE in_catalog=1 AND similar_fetched_at IS NULL",
    "leaderboards_list": "SELECT COUNT(*) FROM games WHERE in_catalog=1 AND has_leaderboards=1 "
    "AND boards_fetched_at IS NULL",
    "leaderboards": "SELECT COUNT(*) FROM leaderboards WHERE fetched_at IS NULL",
    "players": "SELECT COUNT(*) FROM players WHERE status IS NULL",
    "ugc_authors": "SELECT COUNT(*) FROM ugc_authors WHERE status IS NULL",
}


def _num(n: float) -> str:
    return f"{int(n):,}".replace(",", " ")


def _duration(seconds: float) -> str:
    seconds = int(seconds)
    h, m = divmod(seconds // 60, 60)
    if h >= 24:
        return f"{h // 24} д {h % 24} ч"
    return f"{h} ч {m:02d} мин" if h else (f"{m} мин" if m else f"{seconds} с")


def _bar(fraction: float) -> str:
    filled = round(BAR * min(max(fraction, 0.0), 1.0))
    return "[" + "#" * filled + "-" * (BAR - filled) + "]"


@dataclass
class _State:
    done: int = 0
    total: int = 0
    failed: int = 0
    req_start: int = 0  # запросов к началу части
    req_chunk: int = 0  # запросов к началу текущего куска


class Monitor:
    """Прогон в запросах: события _process плюс счётчик запросов клиента."""

    def __init__(self, api: YandexGamesApi, conn: sqlite3.Connection, plan: tuple[Part, ...]) -> None:
        self.api = api
        self.conn = conn
        self.plan = plan
        self.pos = -1  # текущая часть, всё до неё выполнено
        self.span = (0, 0)  # части запущенного этапа целиком, сбои учитываются по всем
        self.states = [_State() for _ in plan]
        self.samples: deque[tuple[float, int]] = deque()
        self.pause_until = 0.0
        self._counts: dict[str, int] = {}
        self._counts_at = 0.0

    def begin(self, pos: int) -> None:
        """Запуск или повтор этапа, которому принадлежит часть pos."""
        end = pos
        while end < len(self.plan) and self.plan[end].stage == self.plan[pos].stage:
            end += 1
        self.states[pos:end] = [_State() for _ in range(pos, end)]
        self.span = (pos, end)
        self.pos = pos

    def update(self, label: str, done: int, total: int, failed: int) -> None:
        if self.pos < 0:
            return
        # вторая часть этапа (таблицы лидеров после списка) идёт следующей записью плана
        for pos in range(self.pos, len(self.plan)):
            if self.plan[pos].stage != self.plan[self.pos].stage:
                return
            if self.plan[pos].label == label:
                break
        else:
            return
        st = self.states[pos]
        if not done:  # _process начал работу, счётчики пошли заново
            st.req_start = self.api.requests
        st.done, st.total, st.failed, st.req_chunk = done, total, failed, self.api.requests
        self.pos = pos

    def done(self) -> int:
        return sum(self.states[p].done for p in range(*self.span))

    def failed(self) -> int:
        return sum(self.states[p].failed for p in range(*self.span))

    def status(self, now: float) -> tuple[float, str]:
        """Доля выполненного и строка статуса."""
        spent = self.api.requests
        left = self.remaining()
        fraction = spent / (spent + left) if spent + left else 1.0
        text = f"{100 * fraction:3.0f}%"
        st = self.states[self.pos] if self.pos >= 0 else None
        if st is not None and st.total:
            part = self.plan[self.pos]
            done = self._done(self.pos)
            text += (
                f"  этап {self.pos + 1}/{len(self.plan)} {part.label} {100 * done / st.total:.0f}% "
                f"({_num(done)}/{_num(st.total)})"
            )
        if now < self.pause_until:
            return fraction, text + f"  пауза {self.pause_until - now:.0f} с перед повтором"
        speed = self.speed()
        eta = f"~{_duration(left / speed)}" if speed > 0 else "—"
        return fraction, text + f"  осталось {eta}  {speed:.1f} зап/с"

    def remaining(self) -> float:
        left = 0.0
        for pos in range(len(self.plan)):
            if pos < self.pos:
                continue
            st = self.states[pos]
            if pos == self.pos and st.total:
                left += (st.total - self._done(pos)) * self._per_item(pos)
            else:
                left += self._pending(pos) * PRIOR[self.plan[pos].label]
        return left

    def _per_item(self, pos: int) -> float:
        """Запросов на элемент: замер, пока он не накопился, — ориентир."""
        st = self.states[pos]
        prior = PRIOR[self.plan[pos].label]
        if not st.done:
            return prior
        weight = st.done / (st.done + MEASURE_AFTER)
        return weight * (self.api.requests - st.req_start) / st.done + (1 - weight) * prior

    def _done(self, pos: int) -> float:
        """Готовых элементов с поправкой на текущий кусок: он сохраняется в базу целиком."""
        st = self.states[pos]
        chunk = min(CHUNK, st.total - st.done)
        if chunk <= 0:
            return float(st.done)
        share = (self.api.requests - st.req_chunk) / (chunk * self._per_item(pos))
        return st.done + chunk * min(max(share, 0.0), 0.98)

    def _pending(self, pos: int) -> float:
        """Элементов, ждущих этой части; там, где объём узнаётся позже, — ориентир."""
        label = self.plan[pos].label
        if label == "catalog":
            return float(CATALOG_REQUESTS)
        self._refresh_counts(time.monotonic())
        n = float(self._counts.get(label, 0))
        if label == "leaderboards":  # таблицы в игре узнаются только из её списка
            n += BOARDS_PER_GAME * self._counts.get("leaderboards_list", 0)
        elif label == "players" and not self._is_over("leaderboards"):
            n = max(n, PRIOR_PLAYERS)
        elif label == "ugc_authors" and not self._is_over("game_reviews"):
            n = max(n, PRIOR_AUTHORS)
        return n

    def _is_over(self, label: str) -> bool:
        return any(p.label == label for p in self.plan[: max(self.pos, 0)])

    def _refresh_counts(self, now: float) -> None:
        if now - self._counts_at < COUNTS_EVERY:
            return
        try:
            self._counts = {label: self.conn.execute(sql).fetchone()[0] for label, sql in PENDING.items()}
        except sqlite3.Error as e:
            log.warning("progress counts unavailable: %s", e)
            self._counts = {}
        self._counts_at = now

    def speed(self) -> float:
        if len(self.samples) < 2:
            return 0.0
        (t0, r0), (t1, r1) = self.samples[0], self.samples[-1]
        return (r1 - r0) / (t1 - t0) if t1 > t0 else 0.0

    async def ticker(self, out, screen: Screen | None) -> None:
        last = float("-inf")
        while True:
            now = time.monotonic()
            self.samples.append((now, self.api.requests))
            while len(self.samples) > 2 and self.samples[0][0] < now - SPEED_WINDOW:
                self.samples.popleft()
            try:
                fraction, text = self.status(now)
                if screen is not None:
                    width = shutil.get_terminal_size().columns - 1
                    if len(text) > width:  # узкая консоль: без счётчиков элементов
                        text = re.sub(r" \([^)]*\)", "", text)
                    if len(text) + BAR + 3 <= width:
                        text = f"{_bar(fraction)} {text}"
                    screen.show(text[:width])
                elif now - last >= STATUS_EVERY:
                    print(f"{time.strftime('%H:%M:%S')} {text}", file=out, flush=True)
                    last = now
            except Exception as e:  # индикатор не должен ронять сбор
                log.warning("индикатор прогресса отключён: %r", e)
                return
            await asyncio.sleep(TICK)


class Screen:
    """Верхняя строка консоли занята статусом; записи журнала печатаются поверх неё."""

    def __init__(self, stream) -> None:
        self.stream = stream
        self._drawn = 0

    def write(self, text: str) -> None:
        self.clear()
        self.stream.write(text)
        self.stream.flush()

    def show(self, text: str) -> None:
        self.stream.write("\r" + text + " " * max(self._drawn - len(text), 0))
        self.stream.flush()
        self._drawn = len(text)

    def clear(self) -> None:
        if self._drawn:
            self.stream.write("\r" + " " * self._drawn + "\r")
            self.stream.flush()
            self._drawn = 0

    def flush(self) -> None:
        self.stream.flush()


def _redrawable(stream) -> bool:
    if stream.isatty():
        return True
    # Git Bash подключает консольные программы каналом, но возврат каретки в нём тоже перерисовывает строку
    try:
        return "MSYSTEM" in os.environ and not stat.S_ISREG(os.fstat(stream.fileno()).st_mode)
    except (OSError, ValueError):
        return False


async def run_full(
    api: YandexGamesApi,
    conn: sqlite3.Connection,
    settings: Settings,
    plan: tuple[Part, ...],
    out: Path,
    console: logging.StreamHandler,
) -> None:
    monitor = Monitor(api, conn, plan)
    stream = console.stream
    screen = Screen(stream) if _redrawable(stream) else None
    if screen is not None:
        console.stream = screen
    pipeline.on_progress = monitor.update
    ticker = asyncio.create_task(monitor.ticker(stream, screen))
    started = time.monotonic()
    try:
        for pos, part in enumerate(plan):
            if pos and plan[pos - 1].stage == part.stage:
                continue  # вторая часть этапа: он уже запущен
            for attempt in range(1, PASSES + 1):
                monitor.begin(pos)
                log.info("stage=%s start pass=%d/%d", part.stage, attempt, PASSES)
                await STAGES[part.stage](api, conn, settings)
                failed = monitor.failed()
                if not failed or attempt == PASSES:
                    break
                log.warning("stage=%s failed=%d, повтор через %.0f с", part.stage, failed, RETRY_PAUSE)
                monitor.pause_until = time.monotonic() + RETRY_PAUSE
                await asyncio.sleep(RETRY_PAUSE)
            log.info("stage=%s finished done=%d failed=%d", part.stage, monitor.done(), monitor.failed())
            if monitor.failed():
                log.error(
                    "stage=%s: не обработано %d элементов, повторный запуск их докачает", part.stage, monitor.failed()
                )
        export_csv(conn, out)
        log.info("готово за %s, запросов %s", _duration(time.monotonic() - started), _num(api.requests))
    finally:
        ticker.cancel()
        pipeline.on_progress = None
        if screen is not None:
            console.stream = stream
            screen.clear()
