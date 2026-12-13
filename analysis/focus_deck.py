"""Вторая презентация — только PDF (docs/pitch/focus.pdf): датасет → аналитика → модель.

Три блока отвечают на три вопроса: что собрали, что в данных важно и почему метрике модели можно верить.
Числа берутся из docs/data/*.json и релиза модели; результаты экспериментов, сохранённые только
в документации, переписаны из docs/analytics.pdf с указанием таблицы.

Запуск из корня репозитория:
    uv run --group browser python analysis/focus_deck.py
    uv run --group browser playwright install chromium     # один раз

Для важности признаков нужен релиз модели:
    scripts/model_release.sh fetch model-2026-12-12 artifacts

Финальная презентация (docs/pitch/final.pdf) — другой титул, пять слайдов фокус-версии, переход к видео
и к живому стенду:
    uv run --group browser python analysis/focus_deck.py --deck final
Кадр из ролика для слайда о видео — docs/pitch/video-frame.png:
    ffmpeg -ss 33.9 -i docs/model-video.mp4 -frames:v 1 -vf scale=1280:720 docs/pitch/video-frame.png

Оформление — белое, графит и красный. Шрифт IBM Plex Sans (SIL OFL 1.1) при первом запуске скачивается
в data/fonts/ibm-plex-sans. HTML-версии остаются в data/focus-deck/.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import urllib.request
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright

from recommender.panel import FEATURE_INFO

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/pitch/focus.pdf"
FINAL = ROOT / "docs/pitch/final.pdf"
STAND_SHOT = ROOT / "docs/pitch/shot_card.png"  # скриншот стенда в светлой теме, 1920×1080
STAND_QR = ROOT / "docs/stand-qr.png"
VIDEO_FRAME = ROOT / "docs/pitch/video-frame.png"  # кадр из docs/model-video.mp4: карта игр
STAND_URL = "153.51.181.128.sslip.io"
BUILD = ROOT / "data/focus-deck"
FONTS = ROOT / "data/fonts/ibm-plex-sans"
FONT_URL = (
    "https://raw.githubusercontent.com/IBM/plex/master/packages/plex-sans/fonts/complete/ttf/IBMPlexSans-{name}.ttf"
)
WEIGHTS = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700}

SECTIONS = ("Датасет", "Аналитика", "Модель")
PARTS = SECTIONS  # разделы в навигации; в финальной презентации к ним добавляется «Демо»

# Палитра: белый, графит, красный
INK, TEXT, MUTE, FAINT = "161619", "393939", "6f6f6f", "a8a8a8"
LINE, SOFT = "e0e0e0", "f4f4f4"
RED, RED2, RED3, TINT = "da1e28", "fa4d56", "ff8389", "fff1f1"
GRAY, GRAY2, GRAY3 = "8d8d8d", "525252", "c6c6c6"

# docs/dataset.md, «Что собрано»: строки во всех таблицах выгрузки и размер выгрузки
TABLES = (21_089, 29, 36_888, 570, 339_152, 4_447_560, 119_708, 88_518, 2_324_461, 613_379, 205_433)
DUMP = "2,2 ГБ"

# Группы признаков реранкера — как на панели стенда (recommender.panel.FEATURE_INFO)
GROUPS = {
    "formula": ("Формула", INK),
    "sequence": ("Порядок игр: SASRec", GRAY2),
    "liked": ("Ответы «интересно»", RED),
    "disliked": ("Ответы «неинтересно»", RED3),
    "genres": ("Выбранные жанры", RED2),
    "game": ("Свойства игры", GRAY),
    "session": ("Состояние сессии", GRAY3),
}

# docs/analytics.pdf, таблица 11: итоговая модель против более простых вариантов, одни и те же игроки
OFFLINE = {"hr10": (58.2, 82.5), "tail": (16.4, 64.5), "session": (4.78, 6.98), "auc": (0.547, 0.670)}
# docs/analytics.pdf, таблицы 8 и 9: на чём учится модель и как разбиты люди
TRAINING = [
    ("Векторы описаний", "TF-IDF + LSA, 256 чисел", "название, описание, жанры и теги", "19 548 игр"),
    ("Векторы историй", "PureSVD, 128 чисел", "матрица «игрок × игра» обучающих", "112 130 игроков"),
    ("SASRec", "64 числа, 2 слоя", "истории по порядку времени", "110 943 истории"),
    ("Реранкер", "LightGBM, lambdarank", "сессии и «вернувшийся игрок»", "84 594 группы, 4,4 млн строк"),
    ("Поправка на качество", "байесовское среднее", "оценки от 1 до 5 каталога", "17 тыс. игр с оценками"),
]
PEOPLE = [
    ("Обучающие", "112 130", "векторы историй и SASRec", False),
    ("Игроки реранкера", "5 000", "только реранкер; векторы их не видели", False),
    ("Тестовые", "2 000", "все цифры качества", True),
    ("Авторы отзывов", "5 000", "AUC «понравится»: другие люди", True),
    ("Профили ТЗ", "5", "Precision@5; метки не участвуют ни в чём", True),
]


# Короткие подписи признаков реранкера для графика важности (полные названия — на панели стенда)
SHORT = {
    "formula": "скор формулы",
    "formula_rank": "место по формуле",
    "cf_like_mean": "«интересно»: истории, средняя",
    "cf_like_max": "«интересно»: истории, макс.",
    "cf_dis_mean": "«неинтересно»: истории, средняя",
    "cf_dis_max": "«неинтересно»: истории, макс.",
    "ct_like_mean": "«интересно»: описание, средняя",
    "ct_like_max": "«интересно»: описание, макс.",
    "ct_dis_mean": "«неинтересно»: описание, средняя",
    "ct_dis_max": "«неинтересно»: описание, макс.",
    "seed_sim": "близость к выбранным жанрам",
    "in_genres": "игра из выбранных жанров",
    "liked_genre_share": "доля «интересно» с общим жанром",
    "pop": "популярность",
    "rating": "рейтинг",
    "log_rating_count": "число оценок",
    "age_days": "возраст игры",
    "has_cf": "есть история игроков",
    "n_liked": "сколько «интересно»",
    "n_disliked": "сколько «неинтересно»",
    "step": "номер карточки в сессии",
    "recent_max_sim": "похожесть на недавно показанные",
    "same_dev_last": "тот же разработчик подряд",
    "item_female_share": "доля девушек среди игроков",
    "seq_score": "скор SASRec",
    "seq_rank": "место у SASRec",
}
assert set(SHORT) == set(FEATURE_INFO), "короткие подписи — для всех признаков реранкера"


def n(value: float, digits: int = 0) -> str:
    """Число в русской записи: 4 447 560, 82,5."""
    return f"{value:,.{digits}f}".replace(",", "\u00a0").replace(".", ",")


def load(name: str) -> dict:
    return json.loads((ROOT / "docs/data" / name).read_text(encoding="utf-8"))


def picture(path: Path) -> str:
    """Картинка как data:URL: PDF должен оставаться одним файлом."""
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def importance(artifacts: Path) -> list[tuple[str, float]]:
    """Доля признака в приросте ранжирования — то же, что feature_importance(importance_type="gain")."""
    model = (artifacts / "ranker.txt").read_text(encoding="utf-8")
    names = re.search(r"^feature_names=(.+)$", model, re.M).group(1).split()
    gain = [0.0] * len(names)
    rows = zip(
        re.findall(r"^split_feature=(.+)$", model, re.M),
        re.findall(r"^split_gain=(.+)$", model, re.M),
        strict=True,
    )
    for features, gains in rows:
        for k, g in zip(features.split(), gains.split(), strict=True):
            gain[int(k)] += float(g)
    total = sum(gain)
    return sorted(zip(names, (g / total for g in gain), strict=True), key=lambda row: -row[1])


# --- разметка и графики -----------------------------------------------------------------------------------------------


def e(text: str) -> str:
    return escape(text)


def t(
    x: float,
    y: float,
    text: str,
    size: float = 14,
    color: str = MUTE,
    weight: int = 400,
    anchor="start",
    halo: bool = False,
) -> str:
    """Строка в SVG; halo — белая обводка, чтобы подпись читалась поверх столбца."""
    edge = ' stroke="#fff" stroke-width="3" paint-order="stroke" stroke-linejoin="round"' if halo else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="#{color}"'
        f'{edge} text-anchor="{anchor}">{e(text)}</text>'
    )


def svg(w: int, h: int, parts: list[str]) -> str:
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">{"".join(parts)}</svg>'


def page(section: int, title: str, lead: str, body: str, source: str = "") -> str:
    kicker = f'<div class="kicker"><b>{section:02d}</b>{PARTS[section - 1]}</div>'
    parts = "".join(
        f'<span class="{"on" if k == section else ""}">{k:02d} {name}</span>' for k, name in enumerate(PARTS, 1)
    )
    return (
        '<section class="slide"><div class="head">'
        f'{kicker}<nav class="parts">{parts}</nav><h1>{title}</h1><p class="lead">{lead}</p></div>'
        f'<main class="main">{body}</main>'
        '<footer class="foot"><span>Во что сыграть дальше? · Crows from HSE</span>'
        f'<span>{source}</span><span class="no"></span></footer></section>'
    )


def tail_chart(curve: list[float], c: dict) -> str:
    """Кривая концентрации: какая доля сыгрываний приходится на какую долю каталога."""
    w, h = 640, 404
    left, right, top, bottom = 58, 24, 40, 54
    pw, ph = w - left - right, h - top - bottom

    def x(value: float) -> float:
        return left + pw * value / 100

    def y(value: float) -> float:
        return top + ph * (1 - value / 100)

    def plays(games: float) -> float:  # доля сыгрываний при доле игр games (0–100)
        lo = min(int(games), 99)
        return 100 * (curve[lo] + (curve[lo + 1] - curve[lo]) * (games - lo))

    out = []
    for v in range(0, 101, 25):
        out.append(f'<line x1="{left}" y1="{y(v):.1f}" x2="{w - right}" y2="{y(v):.1f}" stroke="#{LINE}"/>')
        out.append(t(left - 12, y(v) + 5, f"{v}%", 13, FAINT, anchor="end"))
        out.append(t(x(v), h - bottom + 24, f"{v}%", 13, FAINT, anchor="middle"))
    points = " ".join(f"{x(i):.1f},{y(100 * v):.1f}" for i, v in enumerate(curve))
    out.append(f'<polygon points="{left},{y(0):.1f} {points} {x(100):.1f},{y(0):.1f}" fill="#{TINT}"/>')
    out.append(f'<polyline points="{points}" fill="none" stroke="#{RED}" stroke-width="3.5" stroke-linejoin="round"/>')
    a = 100 * c["games_for_50"] / c["games_with_plays"]
    b = 100 * c["games_for_80"] / c["games_with_plays"]
    for gx, title, games in ((a, "50% сыгрываний", c["games_for_50"]), (b, "80% сыгрываний", c["games_for_80"])):
        gy = plays(gx)
        out.append(f'<circle cx="{x(gx):.1f}" cy="{y(gy):.1f}" r="6" fill="#fff" stroke="#{RED}" stroke-width="3"/>')
        if title.startswith("50"):  # подпись вниз-вправо от точки
            lx, ly = x(gx) + 30, y(gy) + 34
            out.append(
                f'<line x1="{x(gx) + 6:.1f}" y1="{y(gy) + 4:.1f}" x2="{lx - 10:.1f}" y2="{ly - 17:.1f}" '
                f'stroke="#{GRAY}" stroke-width="1.5"/>'
            )
        else:  # пунктир вправо, подпись на свободном месте под кривой
            lx, ly = x(57), y(gy) - 4
            out.append(
                f'<line x1="{x(gx) + 8:.1f}" y1="{y(gy):.1f}" x2="{lx - 10:.1f}" y2="{y(gy):.1f}" '
                f'stroke="#{GRAY}" stroke-width="1.5" stroke-dasharray="3 4"/>'
            )
        out.append(t(lx, ly, title, 18, INK, 600))
        out.append(t(lx, ly + 23, f"{n(games)} игр — {gx:.0f}% каталога", 15, MUTE))
    out.append(t(left, 16, "доля сыгрываний", 13.5, MUTE))
    out.append(t(left + pw / 2, h - 10, "игры: от самых популярных к редким, % каталога", 13.5, MUTE, anchor="middle"))
    return svg(w, h, out)


def bars2(rows: list[tuple[str, float, str]], ticks: tuple[float, ...]) -> str:
    """Две горизонтальные полосы с подписями; шкала — 0… последний отсчёт."""
    w, h = 340, 196
    left, right = 16, 70
    pw = w - left - right
    top = ticks[-1]
    out = []
    for k, (label, value, color) in enumerate(rows):
        y0 = k * 94
        bar = pw * value / top
        out.append(t(left, y0 + 16, label, 14.5, TEXT))
        out.append(f'<rect x="{left}" y="{y0 + 28}" width="{bar:.1f}" height="28" fill="#{color}"/>')
        out.append(t(left + bar + 10, y0 + 49, n(value, 3), 19, INK, 600))
    out.append(f'<line x1="{left}" y1="174" x2="{left + pw}" y2="174" stroke="#{LINE}"/>')
    for v in ticks:
        tick = left + pw * v / top
        out.append(f'<line x1="{tick:.1f}" y1="174" x2="{tick:.1f}" y2="179" stroke="#{LINE}"/>')
        out.append(t(tick, 193, n(v, 1), 12.5, FAINT, anchor="middle"))
    return svg(w, h, out)


def quality_line(deciles: list[dict]) -> str:
    """Средняя оценка по децилям популярности."""
    w, h = 340, 196
    left, right, top, bottom = 42, 10, 16, 40
    pw, ph = w - left - right, h - top - bottom
    lo, hi = 3.75, 4.05

    def x(k: int) -> float:
        return left + pw * k / (len(deciles) - 1)

    def y(value: float) -> float:
        return top + ph * (1 - (value - lo) / (hi - lo))

    out = []
    for v in (3.8, 4.0):
        out.append(f'<line x1="{left}" y1="{y(v):.1f}" x2="{w - right}" y2="{y(v):.1f}" stroke="#{LINE}"/>')
        out.append(t(left - 8, y(v) + 5, n(v, 1), 12.5, FAINT, anchor="end"))
    points = " ".join(f"{x(k):.1f},{y(row['ugc_mean']):.1f}" for k, row in enumerate(deciles))
    out.append(f'<polyline points="{points}" fill="none" stroke="#{RED}" stroke-width="3" stroke-linejoin="round"/>')
    for k, row in enumerate(deciles):
        cy = y(row["ugc_mean"])
        out.append(f'<circle cx="{x(k):.1f}" cy="{cy:.1f}" r="4.5" fill="#fff" stroke="#{RED}" stroke-width="2.5"/>')
    out.append(t(left, h - 10, "редкие игры", 13, FAINT))
    out.append(t(w - right, h - 10, "популярные игры", 13, FAINT, anchor="end"))
    return svg(w, h, out)


# Ключ в docs/data/precision5/results.json, подпись, заливка и контур столбца — порядок как в docs/precision5.md
P5_METHODS = (
    ("model", "модель", RED, None),
    ("formula", "формула", RED3, None),
    ("model_genre", "только жанр", TINT, RED2),
    ("popularity", "популярность", INK, None),
    ("catalog", "порядок каталога", GRAY3, None),
)


def p5_chart(p5: dict) -> str:
    """Precision@5 по профилям: все пять методов протокола — модель, формула, только жанр и две базовые выдачи."""
    titles = {
        "puzzles": "Головоломки",
        "race": "Гонки",
        "action": "Боевики",
        "for_girls": "Для девочек",
        "horrors": "Хорроры",
    }
    legend = "".join(
        f'<span><span class="p5key" style="background:#{fill}'
        + (f";box-shadow:inset 0 0 0 1.5px #{edge}" if edge else "")
        + f'"></span>{label}</span>'
        for _, label, fill, edge in P5_METHODS
    )
    groups = [(titles[p["profile"]], p) for p in p5["profiles"]] + [("Среднее", p5["mean"])]
    count = len(P5_METHODS)
    w, h = 540, 292
    left_, right_, top, bottom = 46, 10, 44, 44
    pw, ph = w - left_ - right_, h - top - bottom
    last = len(groups) - 1
    units = [(pw - 114) / last] * last + [114]  # «Среднему» шире: подписи крупнее
    offsets = [sum(units[:g]) for g in range(len(groups))]
    cut = left_ + offsets[last]  # линия перед «Среднее»

    def y(value: float) -> float:
        return top + ph * (1 - value)

    def blocks(row: dict, j: int, base: float, size: float) -> bool:
        """Соседний столбец j верхом заходит в строку подписи с базовой линией base."""
        key = P5_METHODS[j][0] if 0 <= j < count else None
        return bool(key and row[key]) and y(row[key]) < base + 0.22 * size

    out = []
    for v in (0, 0.2, 0.4, 0.6, 0.8, 1):
        out.append(f'<line x1="{left_}" y1="{y(v):.1f}" x2="{w - right_}" y2="{y(v):.1f}" stroke="#{LINE}"/>')
        out.append(t(left_ - 10, y(v) + 5, f"{100 * v:.0f}%", 13, FAINT, anchor="end"))
    out.append(f'<line x1="{cut:.1f}" y1="{top - 8}" x2="{cut:.1f}" y2="{y(0):.1f}" stroke="#{LINE}"/>')
    for g, (name, row) in enumerate(groups):
        mean = g == last
        bw, gap, size, lift = (14, 6, 12, 16) if mean else (12.5, 2, 11, 15)
        pitch = bw + gap
        start = left_ + offsets[g] + units[g] / 2 - (count * bw + (count - 1) * gap) / 2
        prev = None  # правый край и базовая линия подписи предыдущего столбца
        for k, (key, _, fill, edge) in enumerate(P5_METHODS):
            value, bx = row[key], start + k * pitch
            cx = bx + bw / 2
            if not value:
                out.append(t(cx, y(0) - 4, "0", 11, FAINT, anchor="middle"))
                prev = None
                continue
            frame = f' stroke="#{edge}" stroke-width="1.5"' if edge else ""
            out.append(
                f'<rect x="{bx:.1f}" y="{y(value):.1f}" width="{bw}" height="{y(0) - y(value):.1f}" '
                f'fill="#{fill}"{frame}/>'
            )
            # знак % — только у среднего: шкала и так в процентах, а короткие подписи не наезжают на соседей
            text = f"{100 * value:.0f}" + ("%" if mean else "")
            half = size * {"100%": 1.5, "100": 0.9}.get(text, 1.1 if mean else 0.62)  # полуширина подписи
            base = y(value) - 7  # базовая линия подписи над столбцом
            reach = half - (pitch - bw / 2) + 1.5  # насколько подпись зашла бы на соседний столбец
            block_right, block_left = blocks(row, k + 1, base, size), blocks(row, k - 1, base, size)
            shift = 0.0
            if reach > 0 and block_right != block_left:  # сосед выше — подпись уходит в сторону, где свободно
                shift = -reach if block_right else reach
                lower = cut + 2 if mean and k == 0 else left_ - 6  # левее — линия или подписи шкалы
                shift = max(shift, lower - (cx - half))
            if prev and cx + shift - half < prev[0] + 4 and abs(base - prev[1]) < size + 4:
                base = prev[1] - lift  # в одной строке с соседней подписью тесно: эта выше
            out.append(t(cx + shift, base, text, size, INK, 600 if mean else 400, anchor="middle", halo=True))
            prev = (cx + shift + half, base)
        out.append(
            t(
                left_ + offsets[g] + units[g] / 2,
                h - bottom + 24,
                name,
                13.5,
                INK if mean else MUTE,
                600 if mean else 400,
                anchor="middle",
            )
        )
    return f'<div class="p5legend">{legend}</div>' + svg(w, h, out)


def p5_notes(p5: dict) -> tuple[str, ...]:
    """Что нужно знать, чтобы прочитать график честно — docs/precision5.md, «Как понимать результат»."""
    mean = p5["mean"]
    share = [100 * p["relevant_share"] for p in p5["profiles"]]
    total = len(p5["profiles"]) * p5["k"]  # решений на метод: профили по K мест
    games = round((mean["formula"] - mean["model"]) * total / 100)
    how_many = ("ноль игр", "одну игру", "две игры", "три игры", "четыре игры")[games] if games < 5 else f"{games} игр"
    return (
        f"<b>Случайный выбор дал бы {n(min(share))}–{n(max(share))}%</b> — столько в наборе подходящих игр.",
        "<b>«Только жанр» — почти тавтология</b>: разметка дана по тому же жанру.",
        f"<b>Формула и модель — в пределах шума</b>: разошлись на {how_many} из {total}.",
    )


def session_curve(sessions: list[dict], mode: str, buckets: list[tuple[int, int]]) -> list[float]:
    """Доля карточек по вкусу агента — по пятёркам карточек."""
    out = []
    for a, b in buckets:
        cards = [c for s in sessions for c in s[mode] if a <= c["position"] <= b]
        out.append(100 * sum(c["match"] >= 1 for c in cards) / len(cards))
    return out


def trend(labels: list[str], model: list[float], popular: list[float]) -> str:
    w, h = 540, 240
    left, right, top, bottom = 48, 96, 16, 58
    pw, ph = w - left - right, h - top - bottom

    def x(i: int) -> float:
        return left + pw * i / (len(labels) - 1)

    def y(value: float) -> float:
        return top + ph * (1 - value / 80)

    out = []
    for v in range(0, 81, 20):
        out.append(f'<line x1="{left}" y1="{y(v):.1f}" x2="{w - right}" y2="{y(v):.1f}" stroke="#{LINE}"/>')
        out.append(t(left - 10, y(v) + 5, f"{v}%", 13, FAINT, anchor="end"))
    for i, label in enumerate(labels):
        out.append(t(x(i), h - bottom + 26, label, 13, FAINT, anchor="middle"))
    out.append(t(left + pw / 2, h - 10, "номер карточки в сессии", 13, FAINT, anchor="middle"))
    for values, color, name in ((popular, INK, "популярное"), (model, RED, "модель")):
        pts = [(x(i), y(v)) for i, v in enumerate(values)]
        out.append(
            f'<polyline points="{" ".join(f"{px:.1f},{py:.1f}" for px, py in pts)}" fill="none" '
            f'stroke="#{color}" stroke-width="3" stroke-linejoin="round"/>'
        )
        for px, py in pts:
            out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="#fff" stroke="#{color}" stroke-width="2.5"/>')
        out.append(t(pts[-1][0] + 12, pts[-1][1] + 2, name, 13, MUTE))
        out.append(t(pts[-1][0] + 12, pts[-1][1] + 22, f"{values[-1]:.0f}%", 18, INK, 600))
    return svg(w, h, out)


# --- страницы ---------------------------------------------------------------------------------------------------------


def cover() -> str:
    agenda = [
        ("Датасет", "Собрали сами из открытых страниц Яндекс Игр", f"{n(sum(TABLES) / 1e6, 1)} млн записей"),
        ("Аналитика", "Каждое решение в модели — результат замера", "12 из 16 гипотез подтверждены"),
        ("Модель", "Лучше базовой выдачи на каждой проверке", "82,5% против 58,2% по HR@10"),
    ]
    parts = "".join(
        f'<div class="part"><div class="n">{k:02d}</div><h2>{name}</h2><p>{text}</p>'
        f'<span class="k">{figure}</span></div>'
        for k, (name, text, figure) in enumerate(agenda, 1)
    )
    return (
        '<section class="slide cover">'
        '<div class="kicker">Crows from HSE · трек 3 «Вовлечение и возвращение» · декабрь 2026</div>'
        '<h1 class="hero">Собрали данные.<br>Разобрались, что важно.<br>'
        'Обучили модель, <span class="red">которой можно верить</span>.</h1>'
        '<p class="sub">Как сделана персональная выдача игр «Во что сыграть дальше?»: из каких данных, '
        "что в них оказалось важным и почему метрика модели честная</p>"
        f'<div class="agenda">{parts}</div>'
        '<footer class="foot"><span></span><span>docs/analytics.pdf · docs/dataset.md</span>'
        '<span class="no"></span></footer></section>'
    )


def dataset(stats: dict) -> str:
    catalog = stats["catalog_games"]
    by = {row["signal"]: row for row in stats["overview"]}
    rows = [
        ("Истории игроков", "до 50 последних игр открытого профиля, с датой", "played"),
        ("Отзывы с оценкой", "оценка от 1 до 5 и текст из Яндекс Отзывов", "ugc_rating"),
        ("Оценки в профиле", "оценка игрока с игровым профилем", "player_review"),
        ("Таблицы лидеров", "топ-20 рекордов; через них и находили игроков", "leaderboard"),
        ("«Похожие игры»", "по 30 «похожих» на странице каждой игры", "similar"),
        ("Каталог", "описание, 29 жанров, 570 тегов, оценки, дата выхода", None),
    ]

    def tr(name: str, what: str, signal: str | None) -> str:
        row = by[signal] if signal else {"users": 0, "events": catalog, "games": catalog}
        share = 100 * row["games"] / catalog
        people = n(row["users"]) if row["users"] else "—"
        return (
            f'<tr><td class="name">{name}</td><td>{what}</td><td class="r">{people}</td>'
            f'<td class="r strong">{n(row["events"])}</td>'
            f'<td class="r"><span class="cov"><span class="fill" style="width:{share:.0f}%"></span></span>'
            f"{share:.0f}%</td></tr>"
        )

    tiles = (
        f'<div class="tile"><div class="v">{n(catalog)}</div><div class="l">игр в каталоге</div></div>'
        f'<div class="tile"><div class="v">{n(by["played"]["users"])}</div><div class="l">игрока с историей</div></div>'
        f'<div class="tile"><div class="v">{n(by["ugc_rating"]["users"])}</div>'
        '<div class="l">автора отзывов</div></div>'
        f'<div class="tile"><div class="v">{DUMP}</div><div class="l">выгрузка CSV, {len(TABLES)} таблиц</div></div>'
    )
    table = (
        '<table class="tbl"><thead><tr><th>Источник</th><th>Что внутри</th><th class="r">Людей</th>'
        '<th class="r">Записей</th><th>Покрытие каталога</th></tr></thead><tbody>'
        + "".join(tr(*row) for row in rows)
        + "</tbody></table>"
    )
    return page(
        1,
        f"Собрали сами {n(sum(TABLES) / 1e6, 1)} млн записей",
        "Публичные страницы Яндекс Игр, 8 декабря 2026: без чужих аккаунтов и внутренних систем",
        f'<div class="tiles">{tiles}</div>{table}',
        "docs/analytics.pdf, таблица 2 · docs/dataset.md",
    )


def tail(stats: dict) -> str:
    c = stats["plays_concentration"]
    a = 100 * c["games_for_50"] / c["games_with_plays"]
    facts = (
        (n(c["games_for_50"]), f"игр дают половину всех сыгрываний — {a:.0f}% каталога"),
        ("13", f"игр из списка популярного — всего {100 * c['top13_share']:.0f}% сыгрываний"),
        (f"{100 * c['top200_share']:.0f}%", "сыгрываний дают 200 самых популярных игр"),
    )
    right = "".join(
        f'<div class="fact"><div class="v">{value}</div><div class="l">{label}</div></div>' for value, label in facts
    )
    body = (
        f'<div class="cols">{tail_chart(c["curve"], c)}<div class="facts">{right}'
        '<div class="callout">Список популярного показывает всем одно и то же. '
        "<b>Остальные 19 тысяч игр</b> новичок без подбора не увидит</div></div></div>"
    )
    return page(
        1,
        f"Половину сыгрываний дают {a:.0f}% игр",
        f"{n(c['pairs'] / 1e6, 1)} млн пар «игрок — игра» по {n(c['games_with_plays'])} играм: "
        "внимание игроков уходит далеко за пределы списка популярного",
        body,
        "docs/analytics.pdf, раздел 3.3 · docs/data/analytics_stats.json",
    )


def correlations(stats: dict) -> list[tuple[str, float, str]]:
    """Пары сигналов и что из связи следует — docs/analytics.pdf, таблица 4."""
    corr = stats["game_corr"]
    names, matrix = corr["vars"], corr["matrix"]

    def rho(a: str, b: str) -> float:
        return matrix[names.index(a)][names.index(b)]

    own = names.index("desc_len")
    weakest = max(abs(rho("desc_len", other)) for k, other in enumerate(names) if k != own)
    return [
        ("Число оценок ↔ число отзывов", rho("rating_count", "ugc_n"), "Один сигнал популярности — берём один"),
        ("Число оценок ↔ возраст игры", rho("rating_count", "age_days"), "Возраст — отдельный признак реранкера"),
        ("Оценка в Отзывах ↔ в профилях", rho("ugc_mean", "pr_mean"), "Качество — устойчивое свойство игры"),
        ("Игроки в историях ↔ «похожие»", rho("plays", "similar_in"), "Не эталон: тянутся к популярному"),
        ("Доля девушек ↔ рейтинг", rho("female_share", "rating"), "Доля девушек — признак реранкера"),
        ("Длина описания ↔ любой сигнал", weakest, "Ничего не предсказывает — не берём"),
        ("Игроки в историях ↔ оценка", rho("plays", "ugc_mean"), "Качество — отдельная поправка"),
        ("Средняя оценка ↔ доля единиц", rho("ugc_mean", "ugc_1star"), "Качество задаётся единичными оценками"),
    ]


def signals(stats: dict) -> str:
    ticks = "".join(
        f'<span style="left:{50 * (float(v.replace(",", ".")) + 1):.0f}%">{v.replace("-", "−")}</span>'
        for v in ("-1", "-0,5", "0", "0,5", "1")
    )
    scale = f'<div class="scale"><span></span><div class="ax">{ticks}</div><span></span><span></span></div>'
    head = (
        '<div class="crow h"><span>Пара сигналов</span><span></span>'
        '<span class="val">ρ</span><span>Что из этого следует</span></div>'
    )
    rows = []
    for label, value, decision in correlations(stats):
        if label.startswith("Длина"):
            shown, kind = "≤ 0,20", "none"
        else:
            shown = ("−" if value < 0 else "") + n(abs(value), 2)
            kind = "pos" if value > 0 else "neg"
            kind = "none" if abs(value) < 0.1 else kind
        rows.append(
            f'<div class="crow"><span class="lab">{label}</span>'
            f'<span class="axis"><span class="fill {kind}" style="width:{50 * abs(value):.1f}%"></span></span>'
            f'<span class="val">{shown}</span><span class="dec">{decision}</span></div>'
        )
    return page(
        2,
        "Что связано, а что нет",
        "Ранговая корреляция Спирмана по "
        f"{n(stats['game_corr']['n'])} играм: от 0,5 — сильная связь, от 0,2 — умеренная, до 0,1 — связи нет",
        f'{scale}<div class="corr">{head}{"".join(rows)}</div>',
        "docs/analytics.pdf, таблица 4",
    )


def observations(stats: dict) -> str:
    seq = stats["sequence_coherence"]

    def cos(key: str) -> float:
        return seq[key]["content_cos"]

    def genre(key: str) -> int:
        return round(100 * seq[key]["share_genre"])

    deciles = stats["quality_by_pop_decile"]
    ratio = cos("same_player_shuffled") / cos("random_players")
    similarity = (0, 0.1, 0.2)
    panels = [
        (
            "У игрока есть вкус",
            bars2(
                [
                    ("Игры случайных игроков", cos("random_players"), GRAY3),
                    ("Игры одного игрока", cos("same_player_shuffled"), RED),
                ],
                similarity,
            ),
            f"<em>×{n(ratio, 2)}</em> <span>по сходству описаний</span>",
            "Профиль по ответам имеет смысл: «интересно» минус «неинтересно»",
        ),
        (
            "Порядок игр важен",
            bars2(
                [
                    ("Тот же игрок, вперемешку", cos("same_player_shuffled"), GRAY3),
                    ("Подряд сыгранные игры", cos("consecutive"), RED),
                ],
                similarity,
            ),
            f"{genre('same_player_shuffled')}% → <em>{genre('consecutive')}%</em> <span>с общим жанром</span>",
            "Нужна модель последовательности: SASRec предсказывает следующую игру",
        ),
        (
            "Популярность ≠ качество",
            quality_line(deciles),
            "ρ = <em>−0,05</em> <span>популярность и оценка</span>",
            "Качество — отдельная поправка: байесовское среднее оценок",
        ),
    ]
    body = "".join(
        f'<div class="panel"><h3>{title}</h3>{chart}<div class="fact">{fact}</div>'
        f'<div class="dec">{decision}</div></div>'
        for title, chart, fact, decision in panels
    )
    return page(
        2,
        "Три наблюдения — три решения",
        "Сходство описаний — по контентной части векторов, она построена без историй игроков, "
        f"по {n(seq['random_players']['pairs'] / 1e3)} тыс. пар каждого типа",
        f'<div class="panels">{body}</div>',
        "docs/analytics.pdf, разделы 4.2 и 4.6",
    )


def importance_page(artifacts: Path, lead: str | None = None) -> str:
    rows = importance(artifacts)
    top, rest = rows[:12], rows[12:]
    share: dict[str, float] = {}
    for name, value in rows:
        key = FEATURE_INFO[name][1]
        share[key] = share.get(key, 0) + value
    order = sorted(share, key=lambda key: -share[key])

    def bar(label: str, value: float, color: str) -> str:
        return (
            f'<div class="irow"><span class="ilab">{label}</span>'
            f'<span class="itrack"><span class="fill" style="width:{100 * value / top[0][1]:.1f}%;'
            f'background:#{color}"></span>'
            f'</span><span class="ival">{n(100 * value, 1)}%</span></div>'
        )

    bars = [bar(SHORT[name], value, GROUPS[FEATURE_INFO[name][1]][1]) for name, value in top]
    bars.append(bar(f"остальные {len(rest)} признаков", sum(v for _, v in rest), LINE))
    stack = "".join(
        f'<span class="fill" style="width:{100 * share[key]:.2f}%;background:#{GROUPS[key][1]}"></span>'
        for key in order
    )
    legend = "".join(
        f'<div class="lrow"><span class="sw" style="background:#{GROUPS[key][1]}"></span>'
        f'<span>{GROUPS[key][0]}</span><span class="num">{n(100 * share[key], 1)}%</span></div>'
        for key in order
    )
    answers = share["liked"] + share["disliked"]
    pop = dict(rows)["pop"]
    notes = (
        f"<p><b>{n(100 * share['formula'])}%</b> — формула: близость к профилю и популярность, "
        "в основном место кандидата</p>"
        f"<p><b>{n(100 * share['sequence'])}%</b> — порядок игр: место у SASRec</p>"
        f"<p><b>{n(100 * answers, 0)}%</b> — ответы игрока: «интересно» и «неинтересно». Популярность — "
        f"{n(100 * pop, 1)}%, пол игрока не помог и в модель не вошёл</p>"
    )
    body = (
        f'<div class="imp"><div class="ibars">{"".join(bars)}</div><div class="iside">'
        f'<div class="stack">{stack}</div><div class="legend">{legend}</div>'
        f'<div class="inotes">{notes}</div></div></div>'
    )
    return page(
        2,
        "На что опирается модель",
        lead
        or f"Доля признака в приросте ранжирования, реранкер LightGBM релиза model-2026-12-12: {len(rows)} признаков",
        body,
        "релиз model-2026-12-12, ranker.txt · docs/analytics.pdf, раздел 6",
    )


def model() -> str:
    steps = [
        ("Вектор игры", "384 числа: 256 по описанию, жанрам и тегам и 128 по историям игроков", False),
        ("Профиль", "старт по выбранным жанрам + «интересно» − «неинтересно»", False),
        ("300 кандидатов", "формула и SASRec отбирают их из 19 548 игр", False),
        ("Реранкер", "LightGBM по 26 признакам, поправка на качество, штраф за однообразие", True),
        ("Карточка", "одна игра и объяснение: что повлияло на выбор", False),
    ]
    arrow = (
        '<div class="farrow"><svg width="20" height="16" viewBox="0 0 20 16">'
        f'<line x1="0" y1="8" x2="13" y2="8" stroke="#{GRAY}" stroke-width="1.5"/>'
        f'<polygon points="12,2 20,8 12,14" fill="#{GRAY}"/></svg></div>'
    )
    flow = (
        '<div class="flow">'
        + arrow.join(
            f'<div class="fbox{" hot" if hot else ""}"><h3>{title}</h3><p>{text}</p></div>'
            for title, text, hot in steps
        )
        + "</div>"
    )
    train = "".join(
        f'<tr><td class="name">{name}</td><td class="how">{how}</td><td>{what}</td>'
        f'<td class="r strong">{size}</td></tr>'
        for name, how, what, size in TRAINING
    )
    table = (
        '<table class="tbl parts4"><thead><tr><th>Часть модели</th><th>Как сделана</th><th>На чём учится</th>'
        '<th class="r">Сколько</th></tr></thead><tbody>' + train + "</tbody></table>"
    )
    stats = (
        '<div class="vstat"><div class="v">9 мс</div><div class="l">на карточку с объяснением: процессор, '
        "без GPU</div></div>"
        '<div class="vstat"><div class="v">65 МБ</div><div class="l">модель целиком, живёт в памяти API</div></div>'
    )
    return page(
        3,
        "Как устроена модель",
        "Цепочка из простых частей: каждый шаг проверен замером",
        f'{flow}<div class="lower">{table}<div class="vstats">{stats}</div></div>',
        "docs/analytics.pdf, таблица 8 · docs/architecture.md",
    )


def metric() -> str:
    groups = "".join(
        f'<div class="grow{" check" if check else ""}"><span class="dot"></span>'
        f'<span><span class="who">{name}</span><br><span class="role">{role}</span></span>'
        f'<span class="cnt">{count}</span></div>'
        for name, count, role, check in PEOPLE
    )
    points = [
        ("Метки не зависят от модели", "подходящая игра — игра с жанром профиля по каталогу, разметка сохранена"),
        ("Утечка проверяется тестом", "другая разметка проверочного набора меняет только Precision, а не выдачу"),
        ("Будущее — по прошлому", "по первым 10 играм истории: сыграет ли человек в игру из топ-10 дальше"),
        ("Пять независимых проверок", "static, имитация сессии, явные оценки, протокол ТЗ и живые сессии"),
        ("Базовая выдача зафиксирована", "порядок каталога и популярность — одни и те же игры для всех методов"),
    ]
    checklist = "".join(
        f'<div class="point"><span class="i">{k:02d}</span><span><b>{title}.</b> {text}</span></div>'
        for k, (title, text) in enumerate(points, 1)
    )
    limits = (
        "<div><b>25 решений</b>Precision@5 — пять профилей по пять мест: разница в 4 п. п. — одна игра</div>"
        "<div><b>Сыграл ≠ понравилось</b>Поэтому две метрики: «сыграет» и «понравится»</div>"
        "<div><b>Разметка ТЗ строже смысла</b>Игра про машины с жанром «Симуляторы» считается промахом — "
        "реальная точность не ниже приведённой</div>"
    )
    body = (
        '<div class="metric"><div class="groups"><h3>Группы людей не пересекаются</h3>'
        f'{groups}<p class="key"><span class="sq"></span>на них учится&nbsp;&nbsp;<span class="sq m"></span>'
        "на них только проверяем</p></div>"
        '<div class="points"><h3>Почему метрике можно верить</h3>'
        f"{checklist}</div></div>"
        f'<div class="limits">{limits}</div>'
    )
    return page(
        3,
        "Почему метрике можно верить",
        "Никто не проверяется на том, на чём учился, а разметка протокола ТЗ не зависит от модели",
        body,
        "docs/analytics.pdf, раздел 6 · docs/precision5.md · tests/test_precision5.py",
    )


def show(value: float, kind: str) -> str:
    if kind == "int":
        return n(value)
    digits, unit = {"int": (0, ""), "pct0": (0, "%"), "pct1": (1, "%"), "num2": (2, ""), "num3": (3, "")}[kind]
    return n(value * 100 if kind == "pct0" else value, digits) + unit


def results(p5: dict, live: dict) -> str:
    sessions = live["sessions"]
    total = sum(len(s["personal"]) for s in sessions)
    hits = [sum(c["match"] >= 1 for s in sessions for c in s[mode]) for mode in ("base", "personal")]
    mean = p5["mean"]
    rows = [
        (
            "Precision@5, протокол ТЗ",
            f"{len(p5['profiles'])} профилей · {p5['check_size']} игр",
            f"{show(mean['catalog'], 'pct0')} / {show(mean['popularity'], 'pct0')}",
            mean["catalog"],
            mean["model"],
            "pct0",
        ),
        ("HR@10", "2 000 новых игроков", show(OFFLINE["hr10"][0], "pct1"), *OFFLINE["hr10"], "pct1"),
        ("HR@10 в хвосте, без топ-200", "те же игроки", show(OFFLINE["tail"][0], "pct1"), *OFFLINE["tail"], "pct1"),
        (
            "«Интересно» из 60 карточек",
            "имитация сессии · 500 игроков",
            show(OFFLINE["session"][0], "num2"),
            *OFFLINE["session"],
            "num2",
        ),
        (
            "AUC «понравится»",
            "5 000 авторов отзывов · 0,5 — монетка",
            show(OFFLINE["auc"][0], "num3"),
            *OFFLINE["auc"],
            "num3",
        ),
        (
            "Попадания в живой сессии",
            f"{len(sessions)} сессий на стенде · {total} карточек",
            f"{hits[0]} из {total}",
            hits[0],
            hits[1],
            "int",
        ),
    ]
    body_rows = []
    for name, who, base_text, base, model, kind in rows:
        bar = (
            '<span class="pair">'
            f'<span class="fill" style="width:{150 * base / model:.0f}px"></span>'
            '<span class="fill m" style="width:150px"></span></span>'
        )
        body_rows.append(
            f'<tr><td class="name">{name}</td><td class="who">{who}</td><td>{bar}</td>'
            f'<td class="r base">{base_text}</td><td class="r model">{show(model, kind)}</td></tr>'
        )
    table = (
        '<table class="res"><thead><tr><th>Проверка</th><th>На ком</th><th></th>'
        '<th class="r"><span class="sq"></span>Базовая</th>'
        '<th class="r"><span class="sq m"></span>Модель</th></tr></thead>'
        f"<tbody>{''.join(body_rows)}</tbody></table>"
    )
    note = (
        "Базовая — популярность, кроме протокола ТЗ: там порядок каталога и популярность. Против формулы с "
        "SASRec без реранкера HR@10 чуть ниже, 82,5% против 83,4%, — это цена поправки на качество; взамен "
        "«понравится» 0,569 → 0,670"
    )
    return page(
        3,
        "Лучше базовой выдачи на каждой проверке",
        "Одни и те же люди и условия для всех методов",
        f'{table}<p class="note">{note}</p>',
        "docs/analytics.pdf, таблицы 11–12 · docs/data/adaptivity_sessions.json",
    )


def checks(p5: dict, live: dict) -> str:
    buckets = [(1, 5), (6, 10), (11, 15), (16, 20)]
    sessions = live["sessions"]
    cold = [s for s in sessions if s["group"] == "cold"]
    labels = [f"{a}–{b}" for a, b in buckets]
    model, popular = (session_curve(sessions, mode, buckets) for mode in ("personal", "base"))
    cold_model, cold_popular = (session_curve(cold, mode, buckets) for mode in ("personal", "base"))
    facts = (
        (f"{model[-1]:.0f}% <span>против {popular[-1]:.0f}%</span>", f"на карточках 16–20, все {len(sessions)} сессий"),
        (
            f"{cold_model[-1]:.0f}% <span>против {cold_popular[-1]:.0f}%</span>",
            f"то же без выбранных жанров, {len(cold)} стартов",
        ),
    )
    right = "".join(
        f'<div class="fact"><div class="v">{value}</div><div class="l">{label}</div></div>' for value, label in facts
    )
    body = (
        f'<div class="checks"><div><h3>Протокол ТЗ: Precision@5 по профилям</h3>{p5_chart(p5)}'
        f'<div class="p5notes">{"".join(f"<p>{text}</p>" for text in p5_notes(p5))}</div></div>'
        "<div><h3>Живые сессии: доля карточек по вкусу</h3>"
        f'{trend(labels, model, popular)}<div class="facts">{right}</div></div></div>'
    )
    return page(
        3,
        "Выигрыш растёт с каждым ответом",
        "Слева — пять размеченных профилей протокола ТЗ. Справа — живые сессии, отвечает агент с заданным вкусом",
        body,
        "docs/precision5.md · docs/adaptivity.pdf",
    )


def summary() -> str:
    rows = [
        (
            "Датасет",
            "Собрали сами из открытых страниц. Сырые данные в репозиторий не кладём — только модель",
            f"{n(sum(TABLES) / 1e6, 1)} млн записей",
            f"{len(TABLES)} таблиц",
        ),
        (
            "Аналитика",
            "Популярность покрывает малую часть игр, вкус и порядок видны в данных, популярность не равна качеству",
            "12 из 16",
            "гипотез подтверждены",
        ),
        (
            "Модель",
            "Лёгкая и объяснимая: лучше базовой выдачи на каждой проверке",
            f"{n(OFFLINE['hr10'][1], 1)}% против {n(OFFLINE['hr10'][0], 1)}%",
            "HR@10 на новых игроках",
        ),
    ]
    body = "".join(
        f'<div class="srow"><span class="i">{k:02d}</span><h3>{name}</h3><p>{text}</p>'
        f'<div class="k">{figure}<span>{note}</span></div></div>'
        for k, (name, text, figure, note) in enumerate(rows, 1)
    )
    return page(
        3,
        "Что из этого следует",
        "Данные свои, решения измерены, метрика честная",
        f'<div class="sum">{body}</div><p class="next"><b>Что дальше:</b> данные платформы о показах и исходах '
        "игр — по синтетике это главный резерв качества</p>",
        "docs/analytics.pdf, разделы 5–8",
    )


# --- сборка -----------------------------------------------------------------------------------------------------------


def title() -> str:
    """Титул финальной презентации: название и команда на фоне крупных красных кругов."""
    arcs = (
        f'<svg class="tbg" width="1280" height="720" viewBox="0 0 1280 720">'
        f'<circle cx="1290" cy="20" r="236" fill="none" stroke="#{RED}" stroke-width="64"/>'
        f'<circle cx="1290" cy="20" r="404" fill="none" stroke="#{TINT}" stroke-width="56"/>'
        f'<circle cx="1280" cy="720" r="330" fill="#{RED}"/>'
        '<circle cx="1280" cy="720" r="252" fill="none" stroke="#fff" stroke-width="3" opacity=".55"/>'
        "</svg>"
    )
    return (
        f'<section class="slide title">{arcs}<div class="tgrid"><div>'
        '<div class="kicker"><b>Crows from HSE</b>Яндекс Игры · хакатон · трек 3 «Вовлечение и возвращение»</div>'
        '<h1 class="tname">Во что сыграть<br><span class="red">дальше?</span></h1>'
        '<p class="tsub">Персональная выдача игр: какие данные мы собрали, что даёт модель '
        "и почему её результатам можно верить</p></div></div>"
        '<footer class="foot"><span>Crows from HSE · Высшая школа экономики</span>'
        "<span>декабрь 2026</span><span></span></footer></section>"
    )


def video_page() -> str:
    """Переход к ролику: кадр из него и перечень сцен."""
    chapters = [
        "Лента: одна игра за раз и ответы игрока",
        "Каждая игра — вектор из 384 чисел",
        "Игрок — точка на карте, её двигают ответы",
        "300 ближайших игр",
        "Реранкер меняет места после ответа",
        "На что смотрит модель",
        "Результат: 82% против 58%",
    ]
    items = "".join(f'<li><span class="i">{k:02d}</span><span>{text}</span></li>' for k, text in enumerate(chapters, 1))
    frame = ""
    if VIDEO_FRAME.exists():  # нет кадра — слайд остаётся без картинки
        frame = (
            f'<div class="player"><img src="{picture(VIDEO_FRAME)}" alt="">'
            '<span class="play"><svg width="34" height="38" viewBox="0 0 34 38">'
            '<path d="M0 0L34 19L0 38Z" fill="#fff"/></svg></span></div>'
        )
    return page(
        3,
        "Как работает модель — на видео",
        "От векторов и карты игр до реранкера: два минуты на примере реальной сессии",
        f'<div class="showcase">{frame}<div class="chapters"><h3>Что в ролике</h3><ol>{items}</ol></div></div>',
        "docs/model-video.mp4",
    )


def demo_page() -> str:
    """Переход к живому стенду: адрес, QR-код и что покажем."""
    steps = [
        "Выбор жанров и первые карточки",
        "Ответ «интересно»: место 4 → 1",
        "Панель «почему эта игра»",
        "«Играть» — страница Яндекс Игр",
        "Журнал показов и переходов",
    ]
    shot = f'<div class="player still"><img src="{picture(STAND_SHOT)}" alt=""></div>' if STAND_SHOT.exists() else ""
    qr = f'<div class="qr"><img src="{picture(STAND_QR)}" alt="QR-код стенда"></div>' if STAND_QR.exists() else ""
    items = "".join(f"<li>{text}</li>" for text in steps)
    return page(
        4,
        "Демонстрация на стенде",
        "Живой стенд: игрок отвечает «интересно» или «неинтересно» — и следующая карточка уже учитывает ответ",
        f'<div class="showcase">{shot}<div class="demo">{qr}<div class="url">{STAND_URL}</div>'
        f"<h3>Что покажем</h3><ol>{items}</ol></div></div>",
        "сценарий показа — docs/demo.md",
    )


def build_focus(artifacts: Path) -> list[str]:
    """Презентация целиком: датасет → аналитика → модель."""
    global PARTS
    PARTS = SECTIONS
    stats, p5, live = load("analytics_stats.json"), load("precision5/results.json"), load("adaptivity_sessions.json")
    return [
        cover(),
        dataset(stats),
        tail(stats),
        signals(stats),
        observations(stats),
        importance_page(artifacts),
        model(),
        metric(),
        results(p5, live),
        checks(p5, live),
        summary(),
    ]


def build_final(artifacts: Path) -> list[str]:
    """Финальная презентация: данные, результат модели и почему ему верить — затем видео и живой стенд."""
    global PARTS
    PARTS = (*SECTIONS, "Демо")
    stats, p5, live = load("analytics_stats.json"), load("precision5/results.json"), load("adaptivity_sessions.json")
    return [
        title(),
        dataset(stats),
        observations(stats),
        importance_page(
            artifacts,
            lead="Модель отбирает 300 игр по вкусу игрока, а реранкер расставляет им места — вот на что он опирается",
        ),
        results(p5, live),
        metric(),
        video_page(),
        demo_page(),
    ]


def faces() -> str:
    """@font-face с шрифтом внутри: PDF и HTML не зависят от установленных в системе шрифтов."""
    FONTS.mkdir(parents=True, exist_ok=True)
    rules = []
    for name, weight in WEIGHTS.items():
        path = FONTS / f"IBMPlexSans-{name}.ttf"
        if not path.exists():
            with urllib.request.urlopen(FONT_URL.format(name=name), timeout=60) as response:  # noqa: S310
                path.write_bytes(response.read())
        data = path.read_bytes()
        if data[:4] != b"\x00\x01\x00\x00":
            raise SystemExit(f"{path.relative_to(ROOT)} — не TTF-файл, удалите его и запустите снова")
        encoded = base64.b64encode(data).decode()
        rules.append(
            f'@font-face{{font-family:"Plex";font-weight:{weight};'
            f'src:url(data:font/ttf;base64,{encoded})format("truetype")}}'
        )
    return "\n".join(rules)


CSS = """
*{box-sizing:border-box;margin:0;padding:0}
@page{size:1280px 720px;margin:0}
html,body{background:#fff}
body{font-family:"Plex","Helvetica Neue",Arial,sans-serif;color:var(--text);font-size:18px;line-height:1.45;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
.slide{position:relative;display:flex;flex-direction:column;width:1280px;height:720px;padding:52px 72px 40px;
overflow:hidden;break-after:page;page-break-after:always;counter-increment:page}
.slide:last-child{break-after:auto;page-break-after:auto}
svg{display:block}
svg text{font-family:"Plex","Helvetica Neue",Arial,sans-serif}
.head{position:relative;flex:none;margin-bottom:28px}
.kicker{font-size:14px;line-height:20px;font-weight:500;letter-spacing:.07em;text-transform:uppercase;color:var(--mute)}
.kicker b{margin-right:12px;font-weight:600;color:var(--red)}
h1{margin-top:14px;font-size:44px;line-height:1.12;font-weight:600;letter-spacing:-.012em;color:var(--ink)}
.lead{margin-top:12px;max-width:1010px;font-size:19px;line-height:1.4;color:var(--mute)}
.parts{position:absolute;top:1px;right:0;font-size:13px;font-weight:500;letter-spacing:.07em;text-transform:uppercase;
color:var(--faint)}
.parts span{margin-left:20px}
.parts .on{color:var(--red)}
.main{position:relative;flex:1;min-height:0}
.foot{flex:none;display:flex;gap:24px;justify-content:space-between;margin-top:16px;padding-top:10px;
border-top:1px solid var(--line);font-size:12px;color:var(--faint)}
.foot .no::after{content:counter(page) " / __TOTAL__"}
/* титул */
.cover{padding-top:72px}
.hero{margin-top:34px;font-size:52px;line-height:1.12;font-weight:600;letter-spacing:-.015em;color:var(--ink)}
.red{color:var(--red)}
.sub{margin-top:24px;max-width:860px;font-size:22px;line-height:1.45;color:var(--mute)}
.agenda{display:grid;grid-template-columns:repeat(3,1fr);gap:28px;margin-top:auto;padding-top:32px}
.part{display:flex;flex-direction:column;border-top:2px solid var(--ink);padding-top:16px}
.part .n{font-size:15px;font-weight:600;letter-spacing:.07em;color:var(--red)}
.part h2{margin-top:6px;font-size:26px;line-height:1.2;font-weight:600;color:var(--ink)}
.part p{margin-top:8px;font-size:16.5px;line-height:1.45;color:var(--mute)}
.part .k{display:block;margin-top:auto;padding-top:10px;font-size:22px;font-weight:600;color:var(--ink)}
/* общее */
.v{font-weight:600;line-height:1.1;color:var(--ink)}
.l{margin-top:4px;font-size:16px;line-height:1.35;color:var(--mute)}
.cols{display:flex;gap:56px}
.tbl{width:100%;border-collapse:collapse;font-size:16.5px}
.tbl th{padding:8px 14px 8px 0;border-bottom:2px solid var(--ink);font-size:13px;font-weight:500;letter-spacing:.05em;
text-transform:uppercase;text-align:left;color:var(--mute)}
.tbl td{padding:10px 14px 10px 0;border-bottom:1px solid var(--line);vertical-align:middle}
.tbl .r{text-align:right;white-space:nowrap}
.tbl .strong{font-weight:600;color:var(--ink)}
.tbl .name{font-weight:600;color:var(--ink);white-space:nowrap}
/* датасет: что собрано */
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:24px;margin-bottom:14px}
.tiles .v{font-size:40px}
.cov{display:inline-block;width:120px;height:8px;margin-right:10px;background:var(--soft);vertical-align:middle}
.cov .fill{display:block;height:100%;background:var(--red)}
/* датасет: длинный хвост */
.facts{flex:1;display:flex;flex-direction:column;gap:18px}
.fact .v{font-size:44px}
.callout{margin-top:4px;padding:16px 20px;background:var(--tint);font-size:17px;line-height:1.45;color:var(--ink)}
.callout b{color:var(--red)}
/* аналитика: связи сигналов */
.scale{display:grid;grid-template-columns:320px 380px 64px minmax(0,1fr);column-gap:18px;align-items:center}
.scale{height:20px;margin-bottom:6px;font-size:12.5px;color:var(--faint)}
.scale .ax{position:relative}
.scale .ax span{position:absolute;top:0;transform:translateX(-50%)}
.crow{display:grid;grid-template-columns:320px 380px 64px minmax(0,1fr);column-gap:18px;align-items:center;
height:44px;border-bottom:1px solid var(--line);font-size:16px}
.crow.h{padding-bottom:8px;height:30px;border-bottom:2px solid var(--ink);font-size:13px;font-weight:500;
letter-spacing:.05em;text-transform:uppercase;color:var(--mute)}
.crow .lab{white-space:nowrap;color:var(--ink)}
.crow .dec{white-space:nowrap;font-size:15px;color:var(--mute)}
.axis{position:relative;height:44px}
.axis::before{content:"";position:absolute;left:50%;top:6px;bottom:6px;width:1px;background:var(--ink)}
.axis .fill{position:absolute;top:17px;height:10px}
.axis .pos{left:50%;background:var(--red)}
.axis .neg{right:50%;background:var(--gray2)}
.axis .none{left:50%;background:var(--line)}
.val{font-size:18px;font-weight:600;color:var(--ink);text-align:right}
/* аналитика: три наблюдения */
.panels{display:grid;grid-template-columns:repeat(3,1fr);gap:32px}
.panel h3{font-size:22px;line-height:1.25;font-weight:600;color:var(--ink)}
.panel svg{margin-top:16px}
.panel .fact{margin-top:12px;font-size:30px;line-height:1.2;font-weight:600;color:var(--ink)}
.panel .fact em{font-style:normal;color:var(--red)}
.panel .fact span{font-size:19px;font-weight:400;color:var(--mute)}
.panel .dec{margin-top:10px;padding-left:14px;border-left:3px solid var(--red);font-size:16.5px;line-height:1.4}
/* аналитика: важность признаков */
.imp{display:flex;gap:52px}
.ibars{flex:none;width:612px}
.irow{display:grid;grid-template-columns:280px 1fr 52px;column-gap:12px;align-items:center;height:30px;font-size:14.5px}
.ilab{white-space:nowrap;color:var(--text)}
.itrack{position:relative;height:12px;background:var(--soft)}
.itrack .fill{position:absolute;left:0;top:0;bottom:0}
.ival{text-align:right;font-weight:600;color:var(--ink)}
.iside{flex:1;padding-top:2px}
.stack{display:flex;height:22px}
.stack .fill{height:100%}
.legend{margin-top:10px}
.lrow{display:grid;grid-template-columns:14px 1fr 56px;column-gap:12px;align-items:center;height:26px;font-size:15.5px}
.sw{width:12px;height:12px}
.lrow .num{text-align:right;font-weight:600;color:var(--ink)}
.inotes{margin-top:12px;font-size:15.5px;line-height:1.4;color:var(--mute)}
.inotes p{margin-top:8px;padding-left:12px;border-left:2px solid var(--line)}
.inotes b{color:var(--ink)}
/* модель: устройство */
.flow{display:flex;align-items:stretch;margin-bottom:18px}
.fbox{flex:1;padding:13px 15px;border:1.5px solid var(--ink)}
.fbox h3{font-size:17px;line-height:1.25;font-weight:600;color:var(--ink)}
.fbox p{margin-top:5px;font-size:14px;line-height:1.38;color:var(--mute)}
.fbox.hot{background:var(--ink);border-color:var(--ink)}
.fbox.hot h3{color:#fff}
.fbox.hot p{color:#e0e0e0}
.farrow{flex:none;width:34px;display:flex;align-items:center;justify-content:center}
.lower{display:flex;gap:40px}
.tbl.parts4{flex:1;font-size:15px}
.tbl.parts4 td{padding:8px 10px 8px 0}
.tbl.parts4 th:nth-child(1){width:180px}
.tbl.parts4 th:nth-child(2){width:190px}
.tbl.parts4 th:nth-child(4){width:230px}
.tbl.parts4 td:nth-child(-n+2),.tbl.parts4 td:nth-child(4){white-space:nowrap}
.tbl .how{white-space:nowrap;color:var(--mute)}
.vstats{flex:none;width:215px;display:flex;flex-direction:column;gap:14px}
.vstats .v{font-size:38px}
.vstats .l{font-size:15px}
/* модель: метрика */
.metric{display:flex;gap:52px}
.metric h3{margin-bottom:10px;font-size:20px;font-weight:600;color:var(--ink)}
.metric .key{margin-top:10px;font-size:14px;line-height:1.3;color:var(--mute)}
.groups{flex:none;width:470px}
.grow{display:grid;grid-template-columns:12px 1fr 92px;column-gap:14px;align-items:center;height:46px;
border-bottom:1px solid var(--line);font-size:16px}
.grow .dot{width:10px;height:10px;background:var(--gray)}
.grow.check .dot{background:var(--red)}
.grow .who{color:var(--ink);font-weight:600}
.grow .role{font-size:14px;color:var(--mute)}
.grow .cnt{text-align:right;font-weight:600;color:var(--ink)}
.points{flex:1}
.point{display:grid;grid-template-columns:30px 1fr;column-gap:10px;padding:5px 0;font-size:16px;line-height:1.38}
.point .i{font-weight:600;color:var(--red)}
.point b{color:var(--ink);font-weight:600}
.limits{display:grid;grid-template-columns:repeat(3,1fr);gap:28px;margin-top:12px;padding:12px 20px;
background:var(--soft);font-size:14.5px;line-height:1.35;color:var(--mute)}
.limits b{display:block;margin-bottom:2px;font-size:13px;font-weight:600;letter-spacing:.05em;text-transform:uppercase;
color:var(--ink)}
/* модель: результат */
.res{width:100%;border-collapse:collapse;font-size:16.5px}
.res th{padding:8px 14px 8px 0;border-bottom:2px solid var(--ink);font-size:13px;font-weight:500;letter-spacing:.05em;
text-align:left;text-transform:uppercase;color:var(--mute)}
.res th.r{text-align:right;white-space:nowrap}
.res td{padding:12px 14px 12px 0;border-bottom:1px solid var(--line);vertical-align:middle}
.res td.r{text-align:right;white-space:nowrap}
.res .name{font-weight:600;color:var(--ink)}
.res .who{font-size:15px;color:var(--mute)}
.res .base{font-weight:600;color:var(--ink)}
.res .model{font-size:19px;font-weight:600;color:var(--red)}
.pair{display:flex;align-items:center;gap:6px;height:12px}
.pair .fill{display:block;height:10px;background:var(--gray)}
.pair .fill.m{height:12px;background:var(--red)}
.sq{display:inline-block;width:10px;height:10px;margin-right:8px;background:var(--gray);vertical-align:-1px}
.sq.m{background:var(--red)}
.note{margin-top:14px;font-size:15.5px;line-height:1.4;color:var(--mute)}
/* модель: проверки */
.p5legend{display:flex;gap:16px;margin-bottom:4px;font-size:13px;line-height:18px;color:var(--text)}
.p5legend span{display:flex;align-items:center;white-space:nowrap}
.p5legend .p5key{flex:none;width:12px;height:12px;margin-right:7px}
.p5notes{margin-top:8px}
.p5notes p{margin-top:4px;padding-left:12px;border-left:2px solid var(--red);font-size:14.5px;line-height:1.35;
color:var(--mute)}
.p5notes b{font-weight:600;color:var(--ink)}
.checks{display:flex;gap:56px}
.checks h3{margin-bottom:10px;font-size:20px;font-weight:600;color:var(--ink)}
.checks .facts{gap:10px;margin-top:8px}
.checks .fact .v{font-size:36px}
.checks .fact .v span{font-size:20px;font-weight:400;color:var(--mute)}
/* итог */
.srow{display:grid;grid-template-columns:70px 200px 1fr 290px;column-gap:20px;align-items:center;height:112px;
border-bottom:1px solid var(--line)}
.srow .i{font-size:38px;font-weight:600;color:var(--red)}
.srow h3{font-size:24px;font-weight:600;color:var(--ink)}
.srow p{font-size:16.5px;line-height:1.4;color:var(--text)}
.srow .k{text-align:right;font-size:26px;line-height:1.25;font-weight:600;color:var(--ink)}
.srow .k span{display:block;font-size:15px;font-weight:400;color:var(--mute)}
.next{margin-top:18px;font-size:17px;line-height:1.4;color:var(--mute)}
.next b{color:var(--ink)}
/* финальная презентация */
.title{padding-top:84px}
.tbg{position:absolute;top:0;left:0;pointer-events:none}
.tgrid{position:relative;display:flex;flex-direction:column;justify-content:center;flex:1;min-height:0}
.tname{margin-top:44px;font-size:104px;line-height:1.02;font-weight:600;letter-spacing:-.028em;color:var(--ink)}
.tsub{margin-top:40px;max-width:640px;font-size:25px;line-height:1.4;color:var(--mute)}
.title .foot{position:relative;width:820px} /* не заходит на красный круг */
.showcase{display:flex;align-items:center;gap:48px;height:100%}
.player{position:relative;flex:none;width:760px;border-radius:14px;overflow:hidden;border:1px solid var(--line);
box-shadow:0 22px 54px rgba(22,22,25,.18)}
.player img{display:block;width:100%}
.player.still{width:720px;box-shadow:0 22px 54px rgba(22,22,25,.12)}
.play{position:absolute;left:50%;top:50%;display:flex;align-items:center;justify-content:center;width:104px;height:104px;
margin:-52px 0 0 -52px;border-radius:50%;background:var(--red);box-shadow:0 10px 30px rgba(218,30,40,.45)}
.play svg{margin-left:8px}
.chapters{flex:1}
.chapters h3,.demo h3{margin-bottom:12px;font-size:20px;font-weight:600;color:var(--ink)}
.chapters ol,.demo ol{list-style:none}
.chapters li{display:grid;grid-template-columns:30px minmax(0,1fr);column-gap:8px;padding:7px 0;font-size:17px;
line-height:1.35;
color:var(--text)}
.chapters .i{font-weight:600;color:var(--red)}
.demo{flex:1}
.qr{width:136px;height:136px;padding:10px;border:1px solid var(--line);border-radius:12px}
.qr img{display:block;width:100%}
.url{margin-top:12px;font-size:17px;font-weight:600;color:var(--ink)}
.demo h3{margin-top:22px}
.demo li{position:relative;padding:5px 0 5px 22px;font-size:17px;line-height:1.35;color:var(--text)}
.demo li::before{content:"";position:absolute;left:0;top:15px;width:10px;height:2px;background:var(--red)}
"""

# Что должно поместиться: страница, содержание и любая подпись в одну строку — в своих границах, текст SVG — в рисунке
FIT = """
[...document.querySelectorAll('.slide')].flatMap((slide, i) => {
  const box = slide.getBoundingClientRect(), main = slide.querySelector('.main'), out = [];
  if (slide.scrollHeight > slide.clientHeight + 1) out.push([i + 1, 'slide', 'страница выше ' + slide.scrollHeight]);
  if (main && main.scrollHeight > main.clientHeight + 1) {
    out.push([i + 1, 'main', 'содержание выше ' + main.scrollHeight]);
  }
  for (const el of slide.querySelectorAll('main *, .agenda *')) {
    if (el.closest('svg')) continue;
    const r = el.getBoundingClientRect();
    if (r.width && (r.right > box.right - 71 || r.left < box.left + 71)) {
      out.push([i + 1, el.className, 'за краем: ' + el.textContent.slice(0, 40)]);
    }
    if (getComputedStyle(el).whiteSpace === 'nowrap' && el.scrollWidth > el.clientWidth + 1) {
      out.push([i + 1, el.className, 'не влезло: ' + el.textContent.slice(0, 40)]);
    }
  }
  for (const chart of slide.querySelectorAll('svg')) {
    const w = chart.viewBox.baseVal.width, h = chart.viewBox.baseVal.height;
    for (const label of chart.querySelectorAll('text')) {
      const b = label.getBBox();
      if (b.x < -0.5 || b.x + b.width > w + 0.5 || b.y + b.height > h + 0.5) {
        out.push([i + 1, 'svg', 'подпись за рисунком: ' + label.textContent.slice(0, 40)]);
      }
    }
  }
  return out;
})
"""


def render(source: Path, pdf: Path) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.goto(source.as_uri())
        page.evaluate("document.fonts.ready")
        page.emulate_media(media="print")
        for number, where, what in page.evaluate(FIT):
            print(f"  страница {number}: {where} — {what}")
        page.pdf(path=str(pdf), width="1280px", height="720px", print_background=True, prefer_css_page_size=True)
        browser.close()


TOKENS = (
    ("ink", INK),
    ("text", TEXT),
    ("mute", MUTE),
    ("faint", FAINT),
    ("line", LINE),
    ("soft", SOFT),
    ("red", RED),
    ("red2", RED2),
    ("red3", RED3),
    ("tint", TINT),
    ("gray", GRAY),
    ("gray2", GRAY2),
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Презентации в PDF: фокус-версия и финальная")
    parser.add_argument("--deck", choices=("focus", "final"), default="focus", help="какая презентация")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "data/release/model", help="релиз модели")
    args = parser.parse_args()
    if not (args.artifacts / "ranker.txt").exists():
        raise SystemExit("Нет релиза модели: scripts/model_release.sh fetch model-2026-12-12 artifacts")

    slides = build_focus(args.artifacts) if args.deck == "focus" else build_final(args.artifacts)
    out = OUT if args.deck == "focus" else FINAL
    tokens = (":root{", *(f"--{name}:#{value};" for name, value in TOKENS), "}")
    css = faces() + "\n" + "".join(tokens) + "\n" + CSS.replace("__TOTAL__", str(len(slides)))
    document = (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        "<title>Во что сыграть дальше?</title>"
        f"<style>{css}</style></head><body>{''.join(slides)}</body></html>"
    )
    BUILD.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    source = BUILD / f"{args.deck}.html"
    source.write_text(document, encoding="utf-8")
    render(source, out)
    print(f"{out.relative_to(ROOT)} · страниц: {len(slides)}")


if __name__ == "__main__":
    main()
