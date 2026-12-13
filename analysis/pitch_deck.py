"""Презентация на защиту (docs/pitch/pitch.pptx) по плану docs/pitch/README.md — в стиле бренда Яндекса.

Запуск из корня репозитория:
    uv run --with python-pptx --with pillow python analysis/pitch_deck.py
    uv run --with python-pptx --with pillow python analysis/pitch_deck.py --pdf   # ещё и PDF через LibreOffice

Оформление — по бренд-системе Яндекса (360.yandex.ru/brand): шрифт YS Text, светлый фон, графитовый текст,
оранжевый акцент; фиолетовый и жёлтый взяты у сервиса Яндекс Игр. Шрифт нужно установить в системе (архив — на
360.yandex.ru/brand/fonts; в репозиторий его файлы не кладём), иначе редактор подставит другой: на чужом ноутбуке
надёжнее показывать PDF. PDF собирается, только если LibreOffice видит шрифт, — с подставленным шрифтом скрипт
его не оставляет.

Графики и схемы нарисованы фигурами, а не картинками: в любом редакторе они выглядят одинаково. Числа берутся
из тех же источников, что и в analysis/pitch_charts.py.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from functools import cache
from pathlib import Path

import numpy as np
from lxml import etree
from PIL import ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
PITCH = ROOT / "docs" / "pitch"
OUT = PITCH / "pitch.pptx"
FONT = "YS Text"

W, H = 13.333, 7.5  # размер слайда в дюймах
M = 0.6  # поля
GUTTER = 0.35  # между соседними элементами

# Палитра: фон и текст — бренд-система Яндекса, акценты — сервис Яндекс Игр
INK = "34343C"
MUTED = "737373"
FAINT = "A3A3AB"
LINE = "E6E6E6"
CARD = "F6F6F6"
LAVENDER = "F3F6FF"
ORANGE = "FF5900"  # модель и её результат
ORANGE_TINT = "FFECE2"
PURPLE = "6B58FF"  # действие игрока
PURPLE_TINT = "EDEBFF"
YELLOW = "FFCC00"  # ярлык на карточке игры
CATALOG = "B7BDD5"  # базовая выдача «порядок каталога»
DARK = "303233"  # тёмная тема Яндекс Игр
STAND = "153.51.181.128.sslip.io"

NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
MARK = re.compile(r"(\*\*.+?\*\*|~~.+?~~)")

ALIGN = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT, "j": PP_ALIGN.JUSTIFY}
ANCHOR = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}


# --- измерение текста: им нужно и выравнивание, и проверка, что текст влез ------------------------------------------


FOLDERS = (Path.home() / "Library/Fonts", Path("/Library/Fonts"))
FILES = ("YSText-Regular.ttf", "YSText-Bold.ttf")


def font_here() -> bool:
    """Оба начертания YS Text установлены в системе."""
    return all(any((folder / name).exists() for folder in FOLDERS) for name in FILES)


@cache
def _face(bold: bool) -> ImageFont.FreeTypeFont:
    name = "YSText-Bold.ttf" if bold else "YSText-Regular.ttf"
    for folder in FOLDERS:
        if (folder / name).exists():
            return ImageFont.truetype(str(folder / name), 200)
    return ImageFont.load_default(size=200)  # без шрифта оценка грубее — оставляйте запас


def width(text: str, size: float, bold: bool = False) -> float:
    """Ширина строки в дюймах при кегле size (в пунктах)."""
    return _face(bold).getlength(text) / 200 * size / 72


def wraps(text: str, size: float, box: float, bold: bool = False) -> int:
    """Сколько строк займёт текст известной ширины box."""
    words, lines, used = text.split(), 1, 0.0
    space = width(" ", size, bold)
    for word in words:
        w = width(word, size, bold)
        if used and used + space + w > box:
            lines, used = lines + 1, w
        else:
            used += (space if used else 0) + w
    return lines


# --- фигуры ---------------------------------------------------------------------------------------------------------


def rgb(hex_color: str) -> RGBColor:
    return RGBColor.from_string(hex_color)


def plain(obj) -> object:
    """Без ссылки на стиль темы: иначе некоторые редакторы дорисовывают фигурам и линиям тень."""
    style = obj._element.find(qn("p:style"))
    if style is not None:
        obj._element.remove(style)
    return obj


def shape(slide, kind, x, y, w, h, fill=None, edge=None, weight=1.0, radius=None, alpha=None) -> object:
    s = plain(slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h)))
    s.shadow.inherit = False
    if radius is not None:
        s.adjustments[0] = radius / min(w, h)
    if fill:
        s.fill.solid()
        s.fill.fore_color.rgb = rgb(fill)
        if alpha is not None:
            etree.SubElement(s.fill.fore_color._xFill.srgbClr, qn("a:alpha")).set("val", str(int(alpha * 1e5)))
    else:
        s.fill.background()
    if edge:
        s.line.color.rgb = rgb(edge)
        s.line.width = Pt(weight)
    else:
        s.line.fill.background()
    return s


def card(slide, x, y, w, h, fill="FFFFFF", radius=0.28, edge=None, shadow=False) -> object:
    s = shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h, fill=fill, edge=edge, radius=radius)
    if shadow:
        soft_shadow(s)
    return s


def soft_shadow(s, blur=0.22, dist=0.06, alpha=0.14) -> None:
    spPr = s._element.spPr
    for old in spPr.findall(qn("a:effectLst")):
        spPr.remove(old)
    xml = (
        f'<a:effectLst {NS}><a:outerShdw blurRad="{Inches(blur)}" dist="{Inches(dist)}" dir="5400000" '
        f'algn="ctr" rotWithShape="0"><a:srgbClr val="1A1A24"><a:alpha val="{int(alpha * 1e5)}"/></a:srgbClr>'
        "</a:outerShdw></a:effectLst>"
    )
    spPr.append(etree.fromstring(xml))


def gradient(target, stops: list[tuple[float, str]], angle: float | None = None, focus=None) -> None:
    """Заливка градиентом: angle — направление в градусах, а с focus — «шар» с бликом (доли от стороны)."""
    colors = "".join(f'<a:gs pos="{int(p * 1e5)}"><a:srgbClr val="{c}"/></a:gs>' for p, c in stops)
    path = (
        f'<a:lin ang="{int(angle * 6e4)}" scaled="0"/>'
        if angle is not None
        else (
            '<a:path path="circle">'
            + "<a:fillToRect l='{}' t='{}' r='{}' b='{}'/>".format(*(int(v * 1e5) for v in focus or (0, 0, 0, 0)))
            + "</a:path>"
        )
    )
    fill = etree.fromstring(f'<a:gradFill {NS} rotWithShape="1"><a:gsLst>{colors}</a:gsLst>{path}</a:gradFill>')
    spPr = target._element.spPr if hasattr(target, "_element") else target
    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:pattFill", "a:blipFill", "a:grpFill"):
        for old in spPr.findall(qn(tag)):
            spPr.remove(old)
    geom = spPr.find(qn("a:prstGeom"))
    geom.addnext(fill) if geom is not None else spPr.append(fill)


def _settle(stroke, round_join: bool, tail: str | None = None, head: str | None = None) -> None:
    ln = stroke._get_or_add_ln()
    if round_join:
        ln.set("cap", "rnd")
        ln.append(etree.fromstring(f"<a:round {NS}/>"))
    for tag, kind in (("a:headEnd", head), ("a:tailEnd", tail)):
        if kind:
            end = etree.SubElement(ln, qn(tag))
            end.set("type", kind)
            end.set("w", "med")
            end.set("len", "med")


def line(slide, x1, y1, x2, y2, color, weight=1.0, dash=None, arrow=False, alpha=None) -> object:
    c = plain(slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2)))
    c.line.color.rgb = rgb(color)
    c.line.width = Pt(weight)
    if dash:
        c.line.dash_style = dash
    if alpha is not None:
        etree.SubElement(c.line.color._xFill.srgbClr, qn("a:alpha")).set("val", str(int(alpha * 1e5)))
    _settle(c.line, round_join=False, tail="triangle" if arrow else None)
    return c


def polyline(slide, points, color, weight=2.0, arrow=False, dash=None) -> object:
    b = slide.shapes.build_freeform(Inches(points[0][0]), Inches(points[0][1]), scale=1)
    b.add_line_segments([(Inches(x), Inches(y)) for x, y in points[1:]], close=False)
    s = plain(b.convert_to_shape())
    s.shadow.inherit = False
    s.fill.background()
    s.line.color.rgb = rgb(color)
    s.line.width = Pt(weight)
    if dash:
        s.line.dash_style = dash
    _settle(s.line, round_join=True, tail="triangle" if arrow else None)
    return s


def dot(slide, x, y, d, edge, fill="FFFFFF", weight=2.0) -> object:
    return shape(slide, MSO_SHAPE.OVAL, x - d / 2, y - d / 2, d, d, fill=fill, edge=edge, weight=weight)


def check(slide, x, y, size=0.3, color=PURPLE) -> None:
    """Галочка: две линии со скруглёнными концами."""
    polyline(slide, [(x, y + size * 0.52), (x + size * 0.36, y + size * 0.88), (x + size, y + 0.1)], color, 2.6)


def pill(slide, x, y, label, size=14, fill=YELLOW, color=INK, height=0.42, pad=0.26, bold=True) -> float:
    """Ярлык-«стикер» по ширине текста; возвращает ширину."""
    w = width(label, size, bold) + 2 * pad
    shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, height, fill=fill, radius=height / 2)
    text(slide, x, y, w, height, label, size, color, bold=bold, align="c", anchor="m", wrap=False)
    return w


def text(
    slide,
    x,
    y,
    w,
    h,
    content,
    size=16,
    color=INK,
    bold=False,
    align="l",
    anchor="t",
    spacing=None,
    after=0,
    wrap=True,
) -> object:
    """Текстовый блок. В строках **жирное** и ~~жирный акцент~~; список строк — абзацы."""
    if spacing is None:  # абзацы — с воздухом, одиночный блок — плотно
        spacing = 1.2 if isinstance(content, list) else 1.0
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = wrap
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = ANCHOR[anchor]
    for i, paragraph in enumerate(content if isinstance(content, list) else [content]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = ALIGN[align]
        p.line_spacing = spacing
        p.space_after = Pt(after)
        for part in MARK.split(paragraph):
            if not part:
                continue
            accent = part.startswith("~~")
            r = p.add_run()
            r.text = part[2:-2] if part[:2] in ("**", "~~") else part
            r.font.name = FONT
            r.font.size = Pt(size)
            r.font.bold = bold or part[:2] in ("**", "~~")
            r.font.color.rgb = rgb(ORANGE if accent else color)
    return box


def picture(slide, path, x, y, w, h, radius=0.0) -> object:
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    if radius:
        geom = pic._element.spPr.find(qn("a:prstGeom"))
        geom.set("prst", "roundRect")
        geom.find(qn("a:avLst")).append(
            etree.fromstring(f'<a:gd {NS} name="adj" fmla="val {int(radius / min(w, h) * 1e5)}"/>')
        )
    return pic


# --- данные (те же источники, что у analysis/pitch_charts.py) -------------------------------------------------------


def long_tail() -> dict:
    """Сыгрывания по играм: какая доля игр даёт какую долю сыгрываний."""
    plays = Counter()
    with (ROOT / "data/export/player_games.csv").open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["app_id"]:
                plays[row["app_id"]] += 1
    counts = np.sort(np.fromiter(plays.values(), dtype=np.int64))[::-1]
    games = np.arange(1, len(counts) + 1) / len(counts) * 100
    plays_share = np.cumsum(counts) / counts.sum() * 100

    def at(target: int) -> tuple[float, int]:
        i = int(np.searchsorted(plays_share, target))
        return float(games[i]), i + 1

    return {"games": games, "plays": plays_share, "count": len(plays), "pairs": int(counts.sum()), "at": at}


RANK_FALLBACK = {  # то же, что считает релизная модель model-2026-12-12; для машины без релиза
    "before": [
        "Смертельный Спуск!",
        "4x4 Испытатель джипов",
        "Турбо Жига радует глаз",
        "М5 Асфальт 8: Дикие шашки",
        "Кейс Симулятор: Машины",
        "Evo Drift Park",
    ],
    "after": [
        "М5 Асфальт 8: Дикие шашки",
        "NSR: Уличные гонки",
        "Кейс Симулятор: Машины",
        "Melon Sandbox",
        "Ретро Гараж - Механик Авто",
        "4x4 Испытатель джипов",
    ],
    "answered": "Смертельный Спуск!",
    "star": "М5 Асфальт 8: Дикие шашки",
}


def rank_change(artifacts: Path) -> dict:
    """Выдача до и после «интересно» на «Смертельный Спуск!» (профиль «гонки») — как на панели стенда."""
    if not artifacts.exists():
        print(f"  места до/после: нет {artifacts.relative_to(ROOT)}, взяты из RANK_FALLBACK")
        return RANK_FALLBACK
    from recommender import Recommender

    rec = Recommender.load(artifacts)
    answered, genres, n = 274415, ["race"], 6

    def top(liked: list[int], shown: list[int]) -> list[str]:
        score, _ = rec._personal(liked, [], genres, shown)
        sel = rec.selection_scores(score, shown)  # то же, по чему считает место панель стенда
        order = np.argsort(-np.where(np.isfinite(sel), sel, -np.inf))
        return [rec.games[i]["title"] for i in order[:n]]

    before, after = top([], []), top([answered], [answered])
    return {"before": before, "after": after, "answered": before[0], "star": after[0]}


def precision5() -> dict:
    return json.loads((ROOT / "docs/data/precision5/results.json").read_text(encoding="utf-8"))


def adaptivity() -> dict:
    """Доля карточек по вкусу агента по номеру карточки — по четырём пятёркам, для модели и популярного."""
    data = json.loads((ROOT / "docs/data/adaptivity_sessions.json").read_text(encoding="utf-8"))
    buckets = [(1, 5), (6, 10), (11, 15), (16, 20)]

    def share(sessions: list[dict], mode: str) -> list[float]:
        out = []
        for a, b in buckets:
            cards = [c for s in sessions for c in s[mode] if a <= c["position"] <= b]
            out.append(100 * sum(c["match"] >= 1 for c in cards) / len(cards))
        return out

    all_, cold = data["sessions"], [s for s in data["sessions"] if s["group"] == "cold"]
    return {
        "labels": [f"{a}–{b}" for a, b in buckets],
        "all": {"model": share(all_, "personal"), "popular": share(all_, "base"), "n": len(all_)},
        "cold": {"model": share(cold, "personal"), "popular": share(cold, "base"), "n": len(cold)},
    }


# --- общие элементы слайда ------------------------------------------------------------------------------------------

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)
NUMBER = 0


def slide(background="FFFFFF") -> object:
    s = prs.slides.add_slide(prs.slide_layouts[6])
    if isinstance(background, list):
        gradient(s.background.fill._xPr, background, angle=45)
    else:
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = rgb(background)
    return s


def notes(s, speech: str) -> None:
    s.notes_slide.notes_text_frame.text = speech


def count(s, dark=False) -> None:
    """Номер слайда в правом нижнем углу."""
    global NUMBER
    NUMBER += 1
    text(s, W - M - 1.0, 6.98, 1.0, 0.3, f"{NUMBER:02d}", 12, FAINT, align="r", wrap=False)


def header(s, kicker, title, lead=None, dark=False, size=36) -> float:
    """Надзаголовок, заголовок и подзаголовок; отвечает, от какой высоты начинается содержание."""
    text(s, M, 0.40, 9.5, 0.3, kicker, 13, FAINT if dark else MUTED, wrap=False)
    text(s, M, 0.70, W - 2 * M, size / 72 * 1.23, title, size, "FFFFFF" if dark else INK, bold=True, wrap=False)
    if lead:
        text(s, M, 1.44, 12.0, 0.5, lead, 16, "C9C9CF" if dark else MUTED, wrap=False)
    count(s, dark)
    return 2.15 if lead else 1.75


def source(s, note: str, dark=False) -> None:
    text(s, M, 6.98, W - 2 * M - 1.2, 0.3, note, 12, FAINT if not dark else "8E9095", wrap=False)


def stat(s, x, y, value, label, w=3.2, size=44, color=INK, label_color=MUTED) -> float:
    """Крупная цифра с подписью; возвращает занятую высоту."""
    h = size / 72 * 1.23
    text(s, x, y, w, h, value, size, color, bold=True, wrap=False)
    text(s, x, y + h + 0.04, w, 0.3, label, 14, label_color, wrap=False)
    return h + 0.36


def qr_card(s, x, y, w, h, caption="Открыть стенд", size=2.45) -> None:
    card(s, x, y, w, h, shadow=True)
    picture(s, ROOT / "docs/stand-qr.png", x + (w - size) / 2, y + 0.34, size, size)
    text(s, x, y + 0.42 + size, w, 0.4, caption, 18, INK, bold=True, align="c", wrap=False)
    text(s, x, y + 0.82 + size, w, 0.3, STAND, 13, MUTED, align="c", wrap=False)


# --- графики фигурами -----------------------------------------------------------------------------------------------


def long_tail_chart(s, x0, y0, w, h, data: dict) -> None:
    def X(v: float) -> float:
        return x0 + w * v / 100

    def Y(v: float) -> float:
        return y0 + h * (1 - v / 100)

    def Yv(v: float) -> float:  # доля сыгрываний при доле игр v
        return float(np.interp(v, data["games"], data["plays"]))

    for v in range(0, 101, 20):
        line(s, x0, Y(v), x0 + w, Y(v), LINE, 0.75)
        text(s, x0 - 0.75, Y(v) - 0.13, 0.6, 0.26, f"{v}%", 12, MUTED, align="r", wrap=False)
    for v in (0, 25, 50, 75, 100):
        text(s, X(v) - 0.6, y0 + h + 0.1, 1.2, 0.26, f"{v}%", 12, MUTED, align="c", wrap=False)
    text(s, x0, y0 + h + 0.42, w, 0.3, "игры: от самых популярных к редким", 13, MUTED, align="c", wrap=False)
    text(s, x0 - 0.75, y0 - 0.36, 3.0, 0.26, "доля сыгрываний", 13, MUTED, wrap=False)
    line(s, X(0), Y(0), X(100), Y(100), "C9C9D2", 1.25, dash=MSO_LINE.DASH)
    text(s, X(58), Y(50), 3.6, 0.26, "если бы все игры играли одинаково", 13, MUTED, wrap=False)
    xs = [0, *np.arange(0.25, 10.01, 0.25), *np.arange(11, 30, 1), *np.arange(32, 100.1, 2)]
    polyline(s, [(X(v), Y(Yv(v))) for v in xs], ORANGE, 3.5)
    for target, drop in ((50, 0.3), (80, -0.2)):  # подпись то по центру точки, то под ней — мимо диагонали
        gx, n = data["at"](target)
        dot(s, X(gx), Y(target), 0.17, ORANGE, weight=2.5)
        text(
            s,
            X(gx + 2.2),
            Y(target) - drop,
            3.6,
            0.64,
            [f"**{target}% сыгрываний**", f"{n:,} игр — {gx:.0f}% каталога".replace(",", " ")],
            15,
            INK,
            spacing=1.22,
        )


def bars_chart(s, x0, y0, w, h, groups: list[str], series: list[tuple[str, list[float], str]], top=100) -> None:
    """Сгруппированные столбцы: series — название, значения и цвет. Последняя группа стоит отдельно."""

    def Y(v: float) -> float:
        return y0 + h * (1 - v / top)

    for v in range(0, top + 1, 20):
        line(s, x0, Y(v), x0 + w, Y(v), LINE, 0.75)
        text(s, x0 - 0.75, Y(v) - 0.13, 0.6, 0.26, f"{v}%", 12, MUTED, align="r", wrap=False)
    bw, gap = 0.27, 0.07
    unit = w / len(groups)
    line(s, x0 + w - unit, y0, x0 + w - unit, y0 + h, LINE, 1.0)
    for g, name in enumerate(groups):
        span = len(series) * bw + (len(series) - 1) * gap
        left, mean = x0 + unit * (g + 0.5) - span / 2, g == len(groups) - 1
        prev = None  # правый край и верх подписи предыдущего столбца
        for k, (_, values, color) in enumerate(series):
            v, bx = values[g], left + k * (bw + gap)
            if v > 0:
                shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, bx, Y(v), bw, max(Y(0) - Y(v), 0.02), fill=color, radius=0.06)
            lx, ly, size = bx + bw / 2 - 0.4, Y(v) - 0.3, 15 if mean else 12
            if prev and lx < prev[0] and abs(ly - prev[1]) < 0.27:
                ly = prev[1] - 0.27  # соседние столбцы одной высоты: подпись выше
            text(
                s,
                lx,
                ly,
                0.8,
                size / 72 * 1.25,
                f"{v:.0f}%",
                size,
                INK if v else FAINT,
                bold=bool(v) or mean,
                align="c",
                wrap=False,
            )
            prev = (lx + 0.8, ly)
        text(s, x0 + unit * g, y0 + h + 0.12, unit, 0.3, name, 13, INK, bold=mean, align="c")


def legend(s, x, y, items: list[tuple[str, str]]) -> None:
    for label, color in items:
        shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x, y + 0.07, 0.2, 0.2, fill=color, radius=0.05)
        text(s, x + 0.3, y, 2.6, 0.34, label, 13, INK, anchor="m", wrap=False)
        x += 0.3 + width(label, 13) + GUTTER


def trend_chart(s, x0, y0, w, h, labels, model, popular, top=80, axis="номер карточки в сессии") -> None:
    """Линии модели и популярного по ходу сессии; подписи у последних точек."""

    def X(i: int) -> float:
        return x0 + 0.55 + (w - 2.75) * i / (len(labels) - 1)

    def Y(v: float) -> float:
        return y0 + h * (1 - v / top)

    for v in range(0, top + 1, 20):
        line(s, x0, Y(v), x0 + w - 2.2, Y(v), LINE, 0.75)
        text(s, x0 - 0.05, Y(v) - 0.13, 0.5, 0.26, f"{v}%", 12, MUTED, align="r", wrap=False)
    for i, label in enumerate(labels):
        text(s, X(i) - 0.5, y0 + h + 0.12, 1.0, 0.26, label, 12, MUTED, align="c", wrap=False)
    if axis:
        text(s, x0 + 0.55, y0 + h + 0.44, w - 2.75, 0.26, axis, 13, MUTED, align="c", wrap=False)
    for values, color, name in ((popular, INK, "популярное"), (model, ORANGE, "наша модель")):
        pts = [(X(i), Y(v)) for i, v in enumerate(values)]
        polyline(s, pts, color, 3.0)
        for px, py in pts:
            dot(s, px, py, 0.17, color, weight=2.5)
        text(
            s, pts[-1][0] + 0.22, pts[-1][1] - 0.36, 1.5, 0.7, [name, f"**{values[-1]:.0f}%**"], 13, MUTED, spacing=1.15
        )


# --- слайды защиты --------------------------------------------------------------------------------------------------


def cover() -> None:
    s = slide([(0, "E9EEFF"), (0.55, "FFE6E0"), (1, "FFCDB8")])  # лаванда → персик, как на обложках Яндекса
    gradient(  # глянцевые шары — фирменный приём Яндекса
        shape(s, MSO_SHAPE.OVAL, 9.925, 0.45, 2.1, 2.1),
        [(0, "FFD9C4"), (0.5, "FF7A2E"), (1, "E04A00")],
        focus=(32, 22, 32, 34),
    )
    gradient(
        shape(s, MSO_SHAPE.OVAL, 7.55, 5.6, 1.45, 1.45),
        [(0, "FFFFFF"), (0.6, "D3DCFD"), (1, "AEB6D6")],
        focus=(30, 22, 30, 34),
    )
    x = M + pill(s, M, 0.6, "Яндекс Игры") + 0.3
    text(s, x, 0.6, 7.4, 0.42, "хакатон · трек 3 «Вовлечение и возвращение»", 14, INK, anchor="m", wrap=False)
    text(s, M, 2.0, 8.2, 2.3, ["Во что сыграть", "дальше?"], 68, INK, bold=True, spacing=0.98, wrap=False)
    text(
        s,
        M,
        4.55,
        6.7,
        0.95,
        "Сервис показывает по одной игре и после каждого ответа пересчитывает, что показать дальше",
        20,
        INK,
        spacing=1.3,
    )
    team = "Crows from HSE"
    text(s, M, 6.45, 3.0, 0.3, team, 15, INK, bold=True, wrap=False)
    text(s, M + width(team, 15, True) + 0.25, 6.45, 4.5, 0.3, "· Высшая школа экономики", 15, MUTED, wrap=False)
    qr_card(s, 9.2, 2.8, 3.55, 3.6, size=2.2)
    count(s)
    notes(s, "Сервис показывает по одной игре и после каждого ответа пересчитывает, что показать дальше. (0:10)")


def data_slide(tail: dict) -> None:
    s = slide()
    header(
        s,
        "Данные",
        "Половину всех сыгрываний дают 7% игр",
        "Собрали публичные данные Яндекс Игр: каталог, отзывы и последние игры 119 тысяч игроков",
    )
    y = 2.3
    for value, label in (("19 548", "игр в каталоге"), ("119 тыс.", "игроков"), ("4,4 млн", "пар «игрок — игра»")):
        y += stat(s, M, y, value, label, w=3.4, size=40)
    card(s, M, 5.5, 3.4, 1.4, fill=LAVENDER, radius=0.24)
    text(
        s,
        M + 0.22,
        5.68,
        2.96,
        1.06,
        "Популярное показывает 2 000 игрокам одни и те же **13 игр**. Остальные 19 тысяч новичок не увидит",
        13,
        INK,
        spacing=1.22,
    )
    long_tail_chart(s, 5.15, 2.55, 7.5, 3.5, tail)
    pairs = f"{tail['pairs'] / 1e6:.1f}".replace(".", ",")
    source(
        s,
        f"{tail['count']:,} игр с сыгрываниями, {pairs} млн пар «игрок — игра» · данные собраны 8 декабря 2026".replace(
            ",", " "
        ),
    )
    notes(
        s,
        "Мы собрали публичные данные Яндекс Игр: каталог, отзывы и последние игры 119 тысяч игроков. "
        "Чужие аккаунты не трогали. (0:30)\n"
        "Половину всех сыгрываний дают 7% игр. Список популярного показывает 2 000 игрокам одни и те же 13 игр, "
        "а остальные 19 тысяч новичок просто не увидит. Задача — за несколько ответов найти ему его игры.",
    )


STEPS = [  # путь карточки: заголовок, строки, подложка, цвет заголовка
    ("Ответы", ["жанры", "на старте,", "«интересно»,", "«неинтересно»"], PURPLE_TINT, PURPLE),
    ("Профиль", ["точка вкуса:", "**384 числа**", "по описаниям", "и историям"], "FFFFFF", INK),
    ("Кандидаты", ["формула", "+ SASRec:", "**300 игр**", "из 19 548"], "FFFFFF", INK),
    ("Реранкер", ["LightGBM,", "**26**", "признаков"], "FFFFFF", INK),
    ("Качество", ["оценки", "игроков,", "без клонов", "подряд"], "FFFFFF", INK),
    ("Карточка", ["и объяснение:", "почему она,", "место", "до ответа"], ORANGE_TINT, ORANGE),
]


def model_slide() -> None:
    s = slide()
    header(s, "Модель", "Путь одной карточки", "Всё правее «Ответов» — около 9 мс на ноутбуке, без видеокарты")
    gap, ch, cy = 0.26, 3.0, 2.62
    cw = (W - 2 * M - gap * (len(STEPS) - 1)) / len(STEPS)
    xs = [M + k * (cw + gap) for k in range(len(STEPS))]
    x1, x6 = xs[1], xs[-1] + cw
    for x in (x1, x6):  # скобка «сколько это занимает»
        line(s, x, 2.32, x, 2.44, ORANGE, 1.25)
    line(s, x1, 2.44, x6, 2.44, ORANGE, 1.25)
    text(s, x1, 1.99, x6 - x1, 0.3, "≈ 9 мс на весь путь", 13, ORANGE, bold=True, align="c", wrap=False)
    for k, (title, body, fill, ink) in enumerate(STEPS):
        card(s, xs[k], cy, cw, ch, fill=fill, edge=LINE if fill == "FFFFFF" else None, radius=0.24)
        text(s, xs[k] + 0.18, cy + 0.26, cw - 0.36, 0.34, title, 16, ink, bold=True, wrap=False)
        text(s, xs[k] + 0.18, cy + 0.78, cw - 0.36, ch - 1.0, body, 14, INK, spacing=1.32, anchor="m", wrap=False)
        if k:
            line(s, xs[k] - gap + 0.04, cy + ch / 2, xs[k] - 0.04, cy + ch / 2, "A3A3AB", 1.5, arrow=True)
    first, last = xs[0] + cw / 2, xs[-1] + cw / 2
    polyline(
        s,
        [(last, cy + ch + 0.04), (last, cy + ch + 0.5), (first, cy + ch + 0.5), (first, cy + ch + 0.1)],
        PURPLE,
        1.75,
        arrow=True,
    )
    text(
        s,
        M,
        cy + ch + 0.66,
        W - 2 * M,
        0.35,
        "Ответ на карточку добавляется к ответам — и всё считается заново",
        15,
        INK,
        align="c",
        wrap=False,
    )
    notes(
        s,
        "Каждая игра — 384 числа: по описанию и по тому, кто в неё играет. Профиль игрока — точка в том же "
        "пространстве, её двигают ответы. (0:40)\n"
        "Формула и модель последовательностей SASRec отбирают 300 кандидатов, реранкер LightGBM ставит лучших "
        "наверх. Сверху поправка на качество и запрет клонов подряд.\n"
        "Всё это занимает 9 мс на ноутбуке без видеокарты, и каждый шаг объясним.",
    )


DEMO_STEPS = [
    "Выбираем гонки, отвечаем «Интересно» на «Смертельный Спуск!»",
    "На панели видно, почему игра поднялась с 4-го места на 1-е",
    "«Играть»: настоящая страница игры открывается в окне стенда",
    "«Понравилась игра?» — «Да»: результат двигает профиль",
    "F5: всё на месте — карточка, ответы и вкладка «Журнал»",
    "Меняем жанры в меню «…» — ответы остаются",
]


def demo_slide() -> None:
    s = slide(DARK)  # тёмная тема — как у сервиса Яндекс Игр
    header(s, "Демо · 1 минута", "Показываем на живом стенде", "Шесть шагов от первого входа до возвращения", dark=True)
    for k, step in enumerate(DEMO_STEPS):
        y = 2.3 + k * 0.72
        text(s, M, y, 0.5, 0.36, str(k + 1), 20, "BEB5FF", bold=True, anchor="m", wrap=False)
        text(s, M + 0.6, y, 7.6, 0.5, step, 17, "FFFFFF", anchor="m")
    qr_card(s, 9.25, 2.3, 3.5, 4.0)
    source(s, "Запасной план: если стенд или сеть подведут — три скриншота в запасных слайдах", dark=True)
    notes(
        s,
        "Живой стенд, сценарий из docs/demo.md в сокращении. (1:00)\n"
        "1. «Гоночные игры» → «Интересно» на «Смертельный Спуск!».\n"
        "2. На панели «4 → 1»: модель показывает, почему выбрала игру.\n"
        "3. «Играть»: настоящая страница Яндекс Игр в окне стенда, без iframe и без входа в аккаунт.\n"
        "4. «Понравилась игра?» → «Да».\n"
        "5. F5: всё на месте. Вкладка «Журнал».\n"
        "6. «⋯» → «Изменить жанры»: ответы остались.\n"
        "Если сеть или стенд подведут — три скриншота в конце колоды, тот же текст.",
    )


def why_slide(rank: dict) -> None:
    s = slide()
    header(
        s,
        "Объяснение",
        "Почему игра поднялась после ответа",
        f"Профиль «гонки». Ответ — «Интересно» на «{rank['answered']}»; поднялась «{rank['star']}»",
    )
    xl, xr, below = 4.15, 4.98, 6.3

    def row(place: int | None) -> float:
        return 2.8 + (place - 1) * 0.6 if place else below

    def place(games: list[str], title: str) -> int | None:
        return games.index(title) + 1 if title in games else None

    text(s, M, 2.32, xl - 0.28 - M, 0.3, "до ответа", 14, MUTED, bold=True, align="r", wrap=False)
    text(s, xr + 0.22, 2.32, 3.7, 0.3, "после ответа", 14, MUTED, bold=True, wrap=False)
    spots = [
        (t, place(rank["before"], t), place(rank["after"], t)) for t in dict.fromkeys(rank["before"] + rank["after"])
    ]
    for _, a, b in spots:  # сначала все линии, чтобы точки легли поверх
        ya, yb = row(a), row(b)
        hot = a is not None and b is not None and b == 1
        if a and b:
            line(s, xl, ya, xr, yb, ORANGE if hot else "C9C9D2", 4 if hot else 1.5)
        elif a:
            # карточка ушла из выдачи: показанная — фиолетовым, остальные — серым
            line(s, xl, ya, xl + 0.4, ya, PURPLE if a == 1 else "C9C9D2", 1.75, dash=MSO_LINE.DASH)
        else:
            line(s, (xl + xr) / 2, below, xr, yb, "C9C9D2", 1.5)
    for title, a, b in spots:
        ya, yb = row(a), row(b)
        star, shown = a is not None and b == 1, a is not None and b is None and a == 1
        color = ORANGE if star else PURPLE if shown else "8F8F99"
        if a:
            dot(s, xl, ya, 0.2 if star else 0.16, color, fill=color if star else "FFFFFF", weight=2)
            text(
                s,
                M,
                ya - 0.16,
                xl - 0.28 - M,
                0.32,
                title if shown else f"{a}. {title}",
                15,
                INK if star or shown else MUTED,
                bold=star or shown,
                align="r",
                anchor="m",
                wrap=False,
            )
            if shown:
                text(
                    s,
                    M,
                    ya + 0.17,
                    xl - 0.28 - M,
                    0.26,
                    "показали, ответили «Интересно»",
                    12.5,
                    MUTED,
                    align="r",
                    wrap=False,
                )
        if b:
            dot(s, xr, yb, 0.2 if star else 0.16, color, fill=color if star else "FFFFFF", weight=2)
            text(
                s,
                xr + 0.22,
                yb - 0.16,
                3.7,
                0.32,
                f"{title}  {b}.",
                15,
                INK if star else MUTED,
                bold=star,
                anchor="m",
                wrap=False,
            )
    text(
        s,
        (xl + xr) / 2 - 1.5,
        below + 0.14,
        3.0,
        0.26,
        f"ниже {len(rank['before'])}-го места",
        12.5,
        MUTED,
        align="c",
        wrap=False,
    )

    card(s, 9.45, 2.75, 3.3, 2.5, fill=ORANGE_TINT, radius=0.24)
    text(s, 9.67, 2.97, 2.86, 0.32, "Почему она первая", 16, INK, bold=True, wrap=False)
    text(
        s,
        9.67,
        3.45,
        2.86,
        1.65,
        [
            f"По историям игроков после «{rank['answered']}» чаще всего играют именно в неё.",
            "У SASRec она на **1-м месте**.",
        ],
        14,
        INK,
        spacing=1.25,
        after=8,
    )
    text(
        s,
        9.45,
        5.55,
        3.3,
        1.2,
        "Это видно прямо на панели стенда: место там посчитано тем же расчётом",
        13,
        MUTED,
        spacing=1.25,
    )
    source(s, "Модель model-2026-12-12 · место — с учётом штрафа за однообразие, как в «Почему эта игра»")
    notes(
        s,
        "Пример, который просит ТЗ. (0:25)\n"
        "До ответа «М5 Асфальт 8» была четвёртой. После «интересно» на «Смертельный Спуск!» она стала первой.\n"
        "Причина: по историям игроков после «Смертельного Спуска» чаще всего играют именно в неё — у SASRec она "
        "первая. Это видно прямо на панели стенда, место там посчитано тем же расчётом.",
    )


def precision_slide(p5: dict) -> None:
    s = slide()
    header(
        s,
        "Качество подбора",
        "Precision@5: 72% у модели против 20% и 8% у базовых",
        "Протокол из ТЗ: 5 размеченных профилей · обратная связь и проверочный набор не пересекаются · K = 5",
        size=32,
    )
    short = {
        "puzzles": "Головоломки",
        "race": "Гонки",
        "action": "Боевики",
        "for_girls": "Для девочек",
        "horrors": "Хорроры",
    }
    groups = [short[p["profile"]] for p in p5["profiles"]] + ["Среднее"]

    def pct(values: list[float]) -> list[int]:
        return [round(100 * v) for v in values]

    bars_chart(
        s,
        M + 0.75,
        2.9,
        7.6,
        2.9,
        groups,
        [
            ("Итоговая модель", pct([p["model"] for p in p5["profiles"]] + [p5["mean"]["model"]]), ORANGE),
            ("Порядок каталога", pct([p["catalog"] for p in p5["profiles"]] + [p5["mean"]["catalog"]]), CATALOG),
            ("Популярность", pct([p["popularity"] for p in p5["profiles"]] + [p5["mean"]["popularity"]]), INK),
        ],
    )
    legend(s, M + 0.75, 2.2, [("Итоговая модель", ORANGE), ("Порядок каталога", CATALOG), ("Популярность", INK)])
    x = 9.6
    text(s, x, 2.2, 3.1, 1.1, f"{round(100 * p5['mean']['model'])}%", 64, ORANGE, bold=True, wrap=False)
    text(s, x, 3.3, 3.1, 0.3, "в среднем у итоговой модели", 14, MUTED, wrap=False)
    for k, (key, label) in enumerate((("catalog", "порядок каталога"), ("popularity", "популярное"))):
        y = 3.85 + k * 0.62
        text(s, x, y, 1.25, 0.5, f"{round(100 * p5['mean'][key])}%", 28, INK, bold=True, anchor="m", wrap=False)
        text(s, x + 1.3, y, 1.8, 0.5, label, 14, MUTED, anchor="m", wrap=False)
    card(s, 9.3, 5.08, 3.45, 1.7, fill=LAVENDER, radius=0.24)
    text(
        s,
        9.5,
        5.24,
        3.05,
        1.4,
        "Честно: формула без реранкера даёт **76%** — одна карточка из 25, в пределах шума. Зато модель лучше "
        "угадывает, понравится ли игра: **AUC 0,670 против 0,569**",
        13,
        INK,
        spacing=1.25,
    )
    source(
        s,
        "Проверочный набор — 300 игр, общий для всех · K = 5 · p50 9,4 мс · python -m recommender precision5",
    )
    notes(
        s,
        "Протокол из ТЗ: 5 размеченных профилей; обратная связь и проверочный набор не пересекаются; K = 5; одна "
        "команда. (0:35)\n"
        "В среднем 72% у модели против 20% у порядка каталога и 8% у популярного. Модель выигрывает во всех пяти "
        "профилях, выдача считается за 9 мс.\n"
        "Честно: формула без реранкера даёт 76%. Это одна карточка из 25, в пределах шума. Зато итоговая модель "
        "заметно лучше угадывает, понравится ли игра: AUC 0,670 против 0,569.",
    )


def adaptivity_slide(adapt: dict) -> None:
    s = slide()
    header(
        s,
        "Первый и повторный визит",
        "Учится по ходу сессии",
        "15 живых сессий на стенде: отвечает агент с заданным вкусом, 20 карточек на сессию",
    )
    for x, title, panel in (
        (M, f"Все {adapt['all']['n']} сессий", adapt["all"]),
        (6.8, f"{adapt['cold']['n']} стартов без жанров", adapt["cold"]),
    ):
        text(s, x, 2.05, 5.9, 0.4, title, 18, INK, bold=True, wrap=False)
        trend_chart(s, x, 2.62, 5.9, 2.62, adapt["labels"], panel["model"], panel["popular"])
    shape(s, MSO_SHAPE.RECTANGLE, 0, 6.1, W, 0.7, fill=LAVENDER)
    text(
        s,
        0,
        6.1,
        W,
        0.7,
        "На 2 000 реальных игроках, которых модель не видела: **HR@10 82,5% против 58,2%** у популярного",
        16,
        INK,
        align="c",
        anchor="m",
        wrap=False,
    )
    source(s, "Живой стенд, модель model-2026-12-12 · подробный разбор — docs/adaptivity.pdf")
    notes(
        s,
        "15 живых сессий на стенде, отвечает агент с заданным вкусом. (0:25)\n"
        "На первых карточках модель и популярное равны, к 16–20-й карточке у модели 65% попаданий, у популярного "
        "35%. Без выбранных жанров разница ещё сильнее: 56% против 18%.\n"
        "На 2 000 реальных игроках, которых модель не видела: HR@10 82,5% против 58,2% у популярного.",
    )


CHECKS = [
    "Профиль сохраняется между визитами",
    "Смена жанров без сброса",
    "Полный сброс профиля",
    "Журнал показов, ответов и переходов",
    "17 мс на ответ",
    "Стенд с автодеплоем",
    "Сценарий проверки с ожидаемыми карточками",
]
SCENARIO = [  # профиль «Гонки» из docs/check-scenario.md: ответ — пришедшая карточка
    ("—", "Смертельный Спуск!", ""),
    ("Интересно", "М5 Асфальт 8: Дикие шашки", "с 4-го на 1-е"),
    ("Неинтересно", "NSR: Уличные гонки", ""),
    ("Интересно", "Кейс Симулятор: Машины", ""),
    ("Неинтересно", "Melon Sandbox", ""),
]


def ready_slide() -> None:
    s = slide()
    header(
        s,
        "Завершённость",
        "Готово к проверке",
        "Всё из ТЗ сделано. Для трёх профилей жюри в сценарии заранее написано, какие карточки придут",
    )
    for k, item in enumerate(CHECKS):
        y = 2.25 + k * 0.62
        check(s, M, y + 0.04)
        text(s, M + 0.5, y, 5.3, 0.4, item, 16, INK, anchor="m", wrap=False)
    card(s, 6.55, 2.25, 6.2, 4.4, edge=LINE, shadow=True)
    text(s, 6.85, 2.5, 5.6, 0.32, "Сценарий для жюри", 16, INK, bold=True, wrap=False)
    text(s, 6.85, 2.88, 5.6, 0.3, "Профиль «Гонки»: те же ответы — те же карточки", 13, MUTED, wrap=False)
    for k, (answer, title, note) in enumerate(SCENARIO):
        y = 3.42 + k * 0.6
        if k:
            line(s, 6.85, y - 0.1, 12.45, y - 0.1, LINE, 0.75)
        text(s, 6.85, y, 0.3, 0.36, str(k + 1), 14, FAINT, bold=True, anchor="m", wrap=False)
        text(s, 7.15, y, 1.25, 0.36, answer, 14, PURPLE if answer != "—" else MUTED, anchor="m", wrap=False)
        text(s, 8.43, y, 4.02, 0.36, f"**{title}**  {note}" if note else title, 13, INK, anchor="m", wrap=False)
    source(s, "docs/check-scenario.md · профили: без предпочтений, головоломки, гонки")
    notes(
        s,
        "Всё из ТЗ сделано и проверяется по docs/check-scenario.md: там для трёх профилей жюри заранее написано, "
        "какие карточки придут. (0:20)",
    )


def summary_slide() -> None:
    s = slide([(0, "E9EEFF"), (0.55, "FFE6E0"), (1, "FFCDB8")])
    gradient(
        shape(s, MSO_SHAPE.OVAL, 10.75, 4.95, 1.5, 1.5),
        [(0, "FFD9C4"), (0.5, "FF7A2E"), (1, "E04A00")],
        focus=(32, 22, 32, 34),
    )
    text(s, M, 0.95, 8.6, 0.3, "Итог", 13, MUTED, wrap=False)
    text(
        s, M, 1.25, 8.7, 1.95, ["Персональная выдача", "на лёгкой модели"], 48, INK, bold=True, spacing=1.0, wrap=False
    )
    text(s, M, 3.35, 8.7, 0.4, "Без GPU и платных API. Объясняет каждый выбор", 20, INK, wrap=False)
    tiles = [
        ("Precision@5", "72%", "против 20% у каталога"),
        ("HR@10 · 2 000 игроков", "82,5%", "против 58,2% — популярное"),
        ("Одна выдача", "9 мс", "ноутбук, без видеокарты"),
    ]
    for k, (label, value, note) in enumerate(tiles):
        x = M + k * 3.0
        card(s, x, 4.05, 2.87, 1.9, shadow=True)
        text(s, x + 0.25, 4.27, 2.5, 0.28, label, 13, MUTED, wrap=False)
        text(s, x + 0.25, 4.6, 2.5, 0.8, value, 44, ORANGE, bold=True, wrap=False)
        text(s, x + 0.25, 5.45, 2.45, 0.3, note, 12.5, INK, wrap=False)
    text(
        s,
        M,
        6.2,
        8.9,
        0.62,
        "Ограничение: модель не дообучается на игроках стенда. Следующий шаг — данные платформы о показах "
        "и исходах игр",
        14,
        MUTED,
        spacing=1.25,
    )
    qr_card(s, 9.75, 0.95, 3.0, 3.75, size=2.15)
    count(s)
    notes(
        s,
        "Персональная выдача на лёгкой модели, без GPU и платных API, объясняет каждый выбор. (0:15)\n"
        "Ограничение: модель не дообучается на игроках стенда. Следующий шаг — данные платформы о показах "
        "и исходах игр (docs/synthetic.md).",
    )


# --- запасные слайды ------------------------------------------------------------------------------------------------


def backup(kicker: str, question: str, speech: str = "") -> object:
    s = slide()
    header(s, f"Запасной слайд · {kicker}", question, size=32)
    if speech:
        notes(s, speech)
    return s


def points(s, x, y, w, items: list[str], size=15, pitch=0.75) -> None:
    """Тезисы с галочками."""
    for k, item in enumerate(items):
        check(s, x, y + k * pitch + 0.07, size=0.26)
        text(s, x + 0.5, y + k * pitch, w - 0.5, pitch - 0.08, item, size, INK, spacing=1.22)


def shot(s, name: str, crop: tuple[int, int, int, int], x, y, w) -> float:
    """Кадр стенда со скруглёнными углами: crop — видимая область в пикселях исходника 1920×1080. Даёт высоту."""
    left, top, right, bottom = crop
    h = w * (bottom - top) / (right - left)
    pic = picture(s, PITCH / name, x, y, w, h, radius=0.16)
    pic.crop_left, pic.crop_right, pic.crop_top, pic.crop_bottom = (
        left / 1920,
        1 - right / 1920,
        top / 1080,
        1 - bottom / 1080,
    )
    return h


OFFLINE = [  # итоговая модель против списка популярного на 2 000 отложенных игроков: docs/model.pdf, раздел 6
    ("HR@10", ["есть ли в топ-10 игра,", "в которую игрок потом сыграл"], 82.5, 58.2, True, 100),
    ("HR@10 в хвосте", ["то же без 200 самых", "популярных игр"], 64.5, 16.4, True, 100),
    ("«Интересно» из 60", ["карточек за сессию,", "имитация на 500 игроках"], 6.98, 4.78, False, 8),
]


def backup_offline() -> None:
    s = backup(
        "качество",
        "Как модель на реальных игроках?",
        "HR@10 82,5% против 58,2%, в хвосте 64,5% против 16,4%, «интересно» за 60 карточек 6,98 против 4,78.",
    )
    floor, top = 6.15, 2.35
    for k, (name, note, ours, base, percent, scale) in enumerate(OFFLINE):
        x = M + k * 4.08
        text(s, x, 1.82, 3.8, 0.4, name, 20, INK, bold=True, wrap=False)
        text(s, x, 2.3, 3.8, 0.6, note, 14, MUTED, spacing=1.25)
        for j, (value, color) in enumerate(((ours, ORANGE), (base, INK))):
            bx, h = x + 0.45 + j * 1.5, top * value / scale
            shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, bx, floor - h, 1.0, h, fill=color, radius=0.08)
            label = f"{value:.1f}%".replace(".", ",") if percent else f"{value:.2f}".replace(".", ",")
            text(s, bx - 0.25, floor - h - 0.5, 1.5, 0.45, label, 24, INK, bold=True, align="c", wrap=False)
            text(s, bx - 0.25, floor + 0.1, 1.5, 0.3, ("модель", "популярное")[j], 13, MUTED, align="c", wrap=False)
        line(s, x, floor, x + 3.4, floor, LINE, 1.0)
    source(s, "2 000 отложенных игроков, которых модель не видела при обучении · docs/model.pdf, раздел 6")


def backup_formula() -> None:
    s = backup(
        "качество",
        "Почему формула по P@5 выше модели?",
        "Одна карточка из 25, в пределах шума. Реранкер выигрывает в «понравится»: AUC 0,670 против 0,569, "
        "и 6,98 против 6,59 «интересно» за сессию.",
    )
    text(s, M, 1.8, 5.8, 0.34, "Precision@5: одна карточка из 25", 17, INK, bold=True, wrap=False)
    for k, (name, value, color) in enumerate((("Формула без реранкера", 76, CATALOG), ("Итоговая модель", 72, ORANGE))):
        y = 2.45 + k * 0.9
        text(s, M, y, 3.0, 0.4, name, 14, INK, anchor="m", wrap=False)
        shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, M + 3.1, y + 0.04, 2.3 * value / 76, 0.32, fill=color, radius=0.08)
        text(s, M + 3.1 + 2.3 * value / 76 + 0.12, y, 0.9, 0.4, f"{value}%", 18, INK, bold=True, anchor="m", wrap=False)
    text(
        s,
        M,
        4.35,
        5.8,
        1.5,
        "Реранкер учили предсказывать, во что игрок сыграет: он учитывает популярность и качество, поэтому "
        "иногда ставит в пятёрку сильный хит не из жанра — боевикам «Разбери Кубик», хоррорам «Купи Брейнрот».",
        14,
        MUTED,
        spacing=1.25,
    )
    x = 7.1
    text(
        s,
        x,
        1.8,
        5.6,
        0.75,
        ["Зато на живых игроках реранкер лучше", "угадывает, понравится ли игра"],
        17,
        INK,
        bold=True,
        spacing=1.2,
    )
    rows = [
        ("AUC по отзывам", "0,670", "0,569"),
        ("«Интересно» за сессию из 60", "6,98", "6,59"),
        ("HR@10 · почти равны", "82,5%", "83,4%"),
    ]
    for head, cx in (("итоговая модель", 10.0), ("формула", 11.75)):
        text(s, x + cx - 7.5, 2.75, 1.4, 0.3, head, 12, MUTED, align="r", wrap=False)
    for k, (name, ours, theirs) in enumerate(rows):
        y = 3.2 + k * 0.66
        line(s, x, y - 0.08, W - M, y - 0.08, LINE, 0.75)
        text(s, x, y, 3.2, 0.46, name, 14, INK, anchor="m", wrap=False)
        text(s, 9.5, y, 1.2, 0.46, f"**{ours}**", 18, INK, align="r", anchor="m", wrap=False)
        text(s, 11.3, y, 1.2, 0.46, theirs, 18, MUTED, align="r", anchor="m", wrap=False)
    line(s, x, 3.2 + len(rows) * 0.66 - 0.08, W - M, 3.2 + len(rows) * 0.66 - 0.08, LINE, 0.75)
    source(s, "docs/precision5.md · docs/model.pdf")


def backup_leak() -> None:
    s = backup(
        "метод",
        "Нет ли утечки меток?",
        "Проверочный набор отдельный, его метки при построении профиля не используются. Тест проверяет, что "
        "другая разметка не меняет выдачу.",
    )
    cy, ch = 2.0, 1.3
    boxes = [
        (M, 3.0, "Ответы на 10 игр", "из 3 000 самых популярных", LAVENDER),
        (4.2, 3.0, "Профиль и модель", "веса обучены заранее", "FFFFFF"),
        (7.8, 2.1, "Топ-5", "выдача", "FFFFFF"),
        (10.5, 2.25, "Precision@5", "метрика", ORANGE_TINT),
    ]
    for x, w, title, note, fill in boxes:
        card(s, x, cy, w, ch, fill=fill, edge=LINE, radius=0.22)
        text(s, x + 0.15, cy, w - 0.3, ch, [f"**{title}**", note], 14, INK, align="c", anchor="m", spacing=1.25)
    for (xa, wa, *_), (xb, *_) in zip(boxes, boxes[1:], strict=False):
        line(s, xa + wa + 0.07, cy + ch / 2, xb - 0.07, cy + ch / 2, "A3A3AB", 1.5, arrow=True)
    card(s, 10.5, 4.55, 2.25, 1.3, fill=PURPLE_TINT, radius=0.22)
    text(
        s,
        10.58,
        4.55,
        2.09,
        1.3,
        ["**Разметка**", "300 игр", "проверочного набора"],
        14,
        INK,
        align="c",
        anchor="m",
        spacing=1.25,
        wrap=False,
    )
    line(s, 11.625, 4.48, 11.625, cy + ch + 0.07, PURPLE, 1.5, arrow=True)
    text(s, 8.9, 3.78, 2.55, 0.3, "метки идут только сюда", 13, PURPLE, align="r", wrap=False)
    points(
        s,
        M,
        3.95,
        9.6,
        [
            "Обратная связь — 10 игр из 3 000 самых популярных, проверочный набор — 300 других игр",
            "Веса модели обучены заранее на историях игроков и в тесте не настраиваются",
            "Тест проверяет: другая разметка меняет только Precision, а не выдачу",
        ],
        pitch=0.78,
    )
    source(s, "docs/precision5.md · tests/test_precision5.py")


def backup_window() -> None:
    s = backup(
        "окно игры",
        "Окно игры не нарушает правила Яндекса?",
        "Обычная страница игры с рекламой, без входа и чужих кук. Рядом всегда прямая ссылка.",
    )
    shot(s, "shot_game.png", (232, 68, 1688, 1080), M, 1.8, 6.9)
    points(
        s,
        7.9,
        2.05,
        4.85,
        [
            "Открывается обычная страница игры — с рекламой, как на сайте",
            "Без входа в аккаунт и без чужих кук: браузер работает на сервере стенда, в окно идёт картинка",
            "Рядом всегда прямая ссылка «Открыть на Яндекс Играх»",
            "Клик по «Играть» записан отдельно от результата игры",
        ],
        pitch=1.08,
    )
    source(s, "docs/game-window.md")


def backup_cold(adapt: dict) -> None:
    s = backup(
        "первый визит",
        "Что с холодным стартом без жанров?",
        "Первая карточка — популярная, дальше учится по ответам: 9% → 56% за 20 карточек.",
    )
    text(s, M, 1.8, 8.0, 0.34, f"{adapt['cold']['n']} стартов без выбранных жанров", 17, INK, bold=True, wrap=False)
    trend_chart(s, M, 2.4, 8.0, 3.5, adapt["labels"], adapt["cold"]["model"], adapt["cold"]["popular"])
    x, y = 9.4, 2.05
    for label, value, color in (
        ("на карточках 1–5", "9%", MUTED),
        ("на карточках 16–20", "56%", ORANGE),
        ("у популярного на 16–20-й", "18%", MUTED),
    ):
        text(s, x, y, 3.4, 0.75, value, 44, color, bold=True, wrap=False)
        text(s, x, y + 0.78, 3.4, 0.3, label, 14, MUTED, wrap=False)
        y += 1.42
    source(s, "Живой стенд, модель model-2026-12-12 · docs/adaptivity.pdf")


def backup_nn() -> None:
    s = backup(
        "модель",
        "Почему не нейросеть?",
        "Эмбеддинги описаний не дали выигрыша, крупный SASRec обучался хуже маленького. Маленький SASRec в модели "
        "есть и работает без GPU.",
    )
    rows = [
        ("01", "Эмбеддинги описаний", "не дали выигрыша над TF-IDF + LSA по описаниям и жанрам"),
        ("02", "Крупный SASRec", "обучался хуже маленького"),
        ("03", "Маленький SASRec", "в модели есть — и работает без GPU, вместе с LightGBM"),
    ]
    for k, (num, head, note) in enumerate(rows):
        y = 1.95 + k * 1.5
        line(s, M, y - 0.2, W - M, y - 0.2, LINE, 0.75)
        text(s, M, y + 0.25, 0.9, 0.4, num, 20, ORANGE, bold=True, anchor="m", wrap=False)
        text(s, M + 1.1, y, 4.2, 0.9, head, 24, INK, bold=True, anchor="m", wrap=False)
        text(s, M + 5.6, y, 6.5, 0.9, note, 16, MUTED, anchor="m", spacing=1.25)
    line(s, M, 1.95 + len(rows) * 1.5 - 0.2, W - M, 1.95 + len(rows) * 1.5 - 0.2, LINE, 0.75)
    source(s, "docs/model.pdf, раздел 7")


def backup_resources() -> None:
    s = backup(
        "архитектура",
        "Как устроено и сколько ресурсов?",
        "API с моделью — 262 МиБ памяти, окно игры — около 0,8 ГБ на открытую игру, 17 мс на ответ.",
    )
    tiles = [
        ("API с моделью", "262 МиБ", "в простое; модель целиком в памяти"),
        ("Окно игры", "~0,8 ГБ", "на каждую открытую игру, до трёх; лимит 3 ГБ"),
        ("Ответ на карточку", "17 мс", "p50 по HTTP, ноутбук, один поток"),
    ]
    for k, (label, value, note) in enumerate(tiles):
        x = M + k * 4.08
        card(s, x, 1.9, 3.85, 2.25, shadow=True)
        text(s, x + 0.3, 2.15, 3.3, 0.3, label, 14, MUTED, wrap=False)
        text(s, x + 0.3, 2.5, 3.4, 0.85, value, 44, INK, bold=True, wrap=False)
        text(s, x + 0.3, 3.42, 3.3, 0.55, note, 13, INK, spacing=1.25)
    text(s, M, 4.55, 11.0, 0.34, "Что ещё измерено", 17, INK, bold=True, wrap=False)
    table = [
        ("Ранжирование: кандидаты + реранкер", "9,4 мс", "9,6 мс"),
        ("Карточка + объяснение + профиль", "—", "15,8 мс"),
        ("Первая карточка сессии", "11,8 мс", "13,0 мс"),
    ]
    for head, cx in (("p50", 10.3), ("p95", 11.6)):
        text(s, cx, 4.98, 1.1, 0.3, head, 12, MUTED, align="r", wrap=False)
    for k, (name, p50, p95) in enumerate(table):
        y = 5.38 + k * 0.5
        line(s, M, y - 0.08, W - M, y - 0.08, LINE, 0.75)
        text(s, M, y, 8.5, 0.36, name, 14, INK, anchor="m", wrap=False)
        text(s, 10.3, y, 1.1, 0.36, p50, 14, INK, align="r", anchor="m", wrap=False)
        text(s, 11.6, y, 1.1, 0.36, p95, 14, MUTED, align="r", anchor="m", wrap=False)
    line(s, M, 5.38 + len(table) * 0.5 - 0.08, W - M, 5.38 + len(table) * 0.5 - 0.08, LINE, 0.75)
    source(s, "Ноутбук MacBook Air (M5, 16 ГБ), один поток · демо-стенд: 4 vCPU, 7,7 ГБ, Docker · docs/architecture.md")


SHOTS = [  # демо без стенда: кадр стенда и тезисы к нему
    (
        "1 из 3",
        "Карточка и объяснение выбора",
        "Выбрали «Гоночные игры», ответили «Интересно» на «Смертельный Спуск!»",
        "shot_card.png",
        (232, 68, 1688, 790),
        [
            "Пришла «М5 Асфальт 8: Дикие шашки»",
            "На панели: 4-е место до ответа, 1-е после",
            "Причины: место в формуле, место у SASRec, близость к жанрам",
        ],
    ),
    (
        "2 из 3",
        "Игра открывается в окне стенда",
        "«Играть» — настоящая страница игры; «Понравилась игра?» — «Да»",
        "shot_game.png",
        (232, 68, 1688, 1080),
        [
            "Страница Яндекс Игр с рекламой, без входа в аккаунт",
            "Ссылка «Открыть на Яндекс Играх» — рядом",
            "Результат игры перекрывает ответ на карточку и двигает профиль",
        ],
    ),
    (
        "3 из 3",
        "Журнал сессии и смена жанров",
        "После F5 всё на месте; жанры меняются без сброса",
        "shot_journal.png",
        (220, 60, 1250, 530),
        [
            "Показы, ответы, переходы в игру и результаты — по времени",
            "Профиль и ответы переживают перезагрузку и новый визит",
            "«Изменить жанры»: ответы остаются, карточка без ответа подбирается заново",
        ],
    ),
]


def backup_shots() -> None:
    for num, title, lead, name, crop, items in SHOTS:
        s = slide()
        header(s, f"Демо без стенда · {num}", title, lead)
        top, bottom = crop[1], crop[3]
        w = min(8.2, 4.45 * (crop[2] - crop[0]) / (bottom - top))  # кадр не ниже 6,65"
        shot(s, name, crop, M, 2.2, w)
        points(s, M + w + 0.55, 2.45, W - M - (M + w + 0.55), items, pitch=1.35)
        notes(s, "Запасной план для демо: тот же текст, что и на живом стенде.")


# --- сборка ---------------------------------------------------------------------------------------------------------


def audit(deck) -> None:
    """Предупреждает о тексте, который не поместится в свой блок (по метрикам фирменного шрифта)."""
    for n, s in enumerate(deck.slides, 1):
        for sh in s.shapes:
            if not sh.has_text_frame or not sh.text_frame.text.strip():
                continue
            tf = sh.text_frame
            box_w, box_h, need = sh.width / 914400, sh.height / 914400, 0.0
            for p in tf.paragraphs:
                runs = [r for r in p.runs if r.text]
                if not runs:
                    continue
                size = max(r.font.size.pt for r in runs if r.font.size)
                bold = any(r.font.bold for r in runs)
                plain = "".join(r.text for r in runs)
                lines = wraps(plain, size, box_w, bold) if tf.word_wrap else 1
                wide = width(plain, size, bold) > box_w + 0.02
                spacing = p.line_spacing if isinstance(p.line_spacing, float) else 1.0
                need += lines * size * 1.23 * spacing / 72
                if not tf.word_wrap and wide:
                    print(f"  слайд {n}: строка шире блока — «{plain[:48]}»")
            if need > box_h + 0.06:
                print(f'  слайд {n}: текст выше блока на {need - box_h:.2f}" — «{tf.text[:48]}»')


def to_pdf(pptx: Path) -> None:
    """PDF через LibreOffice — в своём профиле, и шрифт кладём туда же (user/fonts): из системных папок
    LibreOffice в фоновом режиме YS Text может не увидеть и подставит другой."""
    soffice = shutil.which("soffice") or "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    if not Path(soffice).exists():
        raise SystemExit("Нет LibreOffice — PDF не собран")
    if not font_here():
        raise SystemExit("Нет шрифта YS Text — PDF не собран (360.yandex.ru/brand/fonts)")
    pdf = pptx.with_suffix(".pdf")
    pdf.unlink(missing_ok=True)  # после ошибки не должен остаться старый файл
    with tempfile.TemporaryDirectory(prefix="pitch-deck-") as profile:
        fonts = Path(profile) / "user" / "fonts"
        fonts.mkdir(parents=True)
        for name in FILES:
            shutil.copy(next(folder / name for folder in FOLDERS if (folder / name).exists()), fonts / name)
        done = subprocess.run(
            [
                soffice,
                f"-env:UserInstallation={Path(profile).as_uri()}",
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                str(pptx.parent),
                str(pptx),
            ],
            capture_output=True,
            text=True,
        )
    if done.returncode or not pdf.exists():
        raise SystemExit(f"LibreOffice не собрал PDF:\n{done.stderr.strip()[-400:]}")
    if b"YSText" not in pdf.read_bytes():
        pdf.unlink()
        raise SystemExit("В PDF нет шрифта YS Text — LibreOffice подставил другой, файл удалён")


def main() -> None:
    parser = argparse.ArgumentParser(description="Презентация на защиту по плану docs/pitch/README.md")
    parser.add_argument("--pdf", action="store_true", help="собрать ещё и PDF через LibreOffice")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "data/release/model", help="релиз модели")
    args = parser.parse_args()
    if not font_here():
        print("Шрифт YS Text не установлен: размеры текста примерные, PDF не собрать (360.yandex.ru/brand/fonts)")

    tail, adapt = long_tail(), adaptivity()
    rank, p5 = rank_change(args.artifacts), precision5()
    cover()
    data_slide(tail)
    model_slide()
    demo_slide()
    why_slide(rank)
    precision_slide(p5)
    adaptivity_slide(adapt)
    ready_slide()
    summary_slide()
    backup_offline()
    backup_formula()
    backup_leak()
    backup_window()
    backup_cold(adapt)
    backup_nn()
    backup_resources()
    backup_shots()
    audit(prs)
    prs.core_properties.title, prs.core_properties.author = "Во что сыграть дальше?", "Crows from HSE"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(OUT)
    print(f"{OUT.relative_to(ROOT)} · слайдов: {len(prs.slides)}")
    if args.pdf:
        to_pdf(OUT)
        print(f"{OUT.with_suffix('.pdf').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
