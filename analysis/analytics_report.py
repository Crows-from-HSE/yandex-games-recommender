# ruff: noqa: E501
"""Единый аналитический отчёт: данные, сигналы игроков и их связи, гипотезы с проверкой, обучение модели, итоги.

Запуск из корня репо:
    uv run --with duckdb python analysis/analytics_stats.py                      # статистика по сырым данным (раз)
    uv run --with matplotlib --with reportlab python analysis/analytics_report.py  # → docs/analytics.pdf

Все числа берутся из сохранённых файлов:
- docs/data/analytics_stats.json — распределения и связи сигналов (analysis/analytics_stats.py);
- data/eval/*.json — офлайн-эксперименты (команды в docs/dataset.md);
- docs/data/precision5/results.json, docs/data/adaptivity_sessions.json — протокол ТЗ и живые сессии.
Числа, которых в файлах нет, взяты из docs/dataset.md и помечены в коде.
"""

from __future__ import annotations

import json
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_LEFT  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import cm  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (  # noqa: E402
    CondPageBreak,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "data/eval"
OUT = ROOT / "docs/analytics.pdf"

# --- палитра: графит, бордовый, белый ---------------------------------------------------------------------------------
RED = "#9B2335"  # наша модель, главный акцент
RED_L = "#D79AA4"
RED_T = "#F7ECEE"
GRAPH = "#2E3138"  # базовая выдача, текст
GRAPH_M = "#6E7179"
GRAPH_L = "#B4B6BC"
GRAPH_T = "#F1F1F3"
GRID = "#E3E3E6"
DIVERGE = LinearSegmentedColormap.from_list("gw r", [GRAPH, "#8D9097", "#FFFFFF", RED_L, RED])

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "text.color": GRAPH, "axes.edgecolor": GRAPH_L,
    "axes.labelcolor": GRAPH_M, "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "axes.grid.axis": "y",
    "grid.color": GRID, "axes.axisbelow": True, "xtick.color": GRAPH_M, "ytick.color": GRAPH_M,
    "legend.frameon": False, "figure.dpi": 200, "savefig.bbox": "tight", "savefig.facecolor": "white",
})  # fmt: skip

FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
pdfmetrics.registerFont(TTFont("DejaVu", str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Mono", str(FONT_DIR / "DejaVuSansMono.ttf")))
pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu", boldItalic="DejaVu-Bold")

S = {
    "title": ParagraphStyle("title", fontName="DejaVu-Bold", fontSize=24, leading=29, textColor=GRAPH, spaceAfter=8),
    "subtitle": ParagraphStyle("subtitle", fontName="DejaVu", fontSize=11.5, leading=16, textColor=GRAPH_M),
    "h1": ParagraphStyle("h1", fontName="DejaVu-Bold", fontSize=16, leading=20, textColor=GRAPH, spaceBefore=4,
                         spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="DejaVu-Bold", fontSize=12, leading=15, textColor=RED, spaceBefore=10,
                         spaceAfter=5),
    "p": ParagraphStyle("p", fontName="DejaVu", fontSize=9.5, leading=13.6, textColor=GRAPH, spaceAfter=5,
                        alignment=TA_LEFT),
    "li": ParagraphStyle("li", fontName="DejaVu", fontSize=9.5, leading=13.6, textColor=GRAPH, leftIndent=12,
                         bulletIndent=2, spaceAfter=1.5),
    "cap": ParagraphStyle("cap", fontName="DejaVu", fontSize=8, leading=10.5, textColor=GRAPH_M, spaceBefore=2,
                          spaceAfter=9),
    "cell": ParagraphStyle("cell", fontName="DejaVu", fontSize=7.8, leading=10, textColor=GRAPH),
    "cellb": ParagraphStyle("cellb", fontName="DejaVu-Bold", fontSize=7.8, leading=10, textColor=GRAPH),
    "code": ParagraphStyle("code", fontName="DejaVu-Mono", fontSize=8, leading=11, leftIndent=8, textColor=GRAPH,
                           backColor=GRAPH_T, borderPadding=5, spaceBefore=3, spaceAfter=8),
    "box": ParagraphStyle("box", fontName="DejaVu", fontSize=9.5, leading=13.6, textColor=GRAPH, backColor=RED_T,
                          borderColor=RED, borderWidth=0, borderPadding=8, leftIndent=8, rightIndent=8,
                          spaceBefore=6, spaceAfter=12),
    "kpi": ParagraphStyle("kpi", fontName="DejaVu-Bold", fontSize=20, leading=23, textColor=RED),
    "kpil": ParagraphStyle("kpil", fontName="DejaVu", fontSize=8, leading=10.5, textColor=GRAPH_M),
}  # fmt: skip

story: list = []
TMP = Path(tempfile.mkdtemp())
fig_no = [0]
tab_no = [0]


# --- форматирование ---------------------------------------------------------------------------------------------------
def num(x: float, d: int = 1) -> str:
    """Число по-русски: пробел между тысячами, запятая, округление половины вверх (9,35 → 9,4)."""
    q = Decimal(str(x)).quantize(Decimal(1).scaleb(-d), ROUND_HALF_UP)
    return f"{q:,.{d}f}".replace(",", " ").replace(".", ",")


def pct(x: float, d: int = 1) -> str:
    return num(100 * x, d) + "%"


def h1(t: str) -> None:
    story.append(CondPageBreak(6 * cm))
    story.append(Paragraph(t, S["h1"]))


def h2(t: str, need: float = 7) -> None:
    story.append(CondPageBreak(need * cm))  # заголовок не остаётся один внизу страницы
    story.append(Paragraph(t, S["h2"]))


def p(t: str) -> None:
    story.append(Paragraph(t, S["p"]))


def bullets(items: list[str]) -> None:
    for t in items:
        story.append(Paragraph(t, S["li"], bulletText="•"))
    story.append(Spacer(1, 4))


def box(t: str) -> None:
    story.append(Paragraph(t, S["box"]))


def code(t: str) -> None:
    story.append(Paragraph(t.replace("\n", "<br/>"), S["code"]))


def figure(fig, caption: str, width_cm: float = 16.5) -> None:
    fig_no[0] += 1
    path = TMP / f"f{fig_no[0]}.png"
    fig.savefig(path)
    plt.close(fig)
    img = Image(str(path))
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth, img.drawHeight = width_cm * cm, width_cm * cm * ratio
    story.append(KeepTogether([img, Paragraph(f"Рис. {fig_no[0]}. {caption}", S["cap"])]))


def table(rows: list[list], widths: list[float], caption: str | None = None, bold_rows: tuple[int, ...] = (),
          red_rows: tuple[int, ...] = ()) -> None:  # fmt: skip
    data = []
    for i, r in enumerate(rows):
        style = S["cellb"] if i == 0 or i in bold_rows else S["cell"]
        data.append([c if not isinstance(c, str) else Paragraph(c, style) for c in r])
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
    cmds = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.HexColor(RED)),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor(GRID)),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]  # fmt: skip
    for r in red_rows:
        cmds.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor(RED_T)))
    t.setStyle(TableStyle(cmds))
    items = [t]
    if caption:
        tab_no[0] += 1
        items.append(Paragraph(f"Таблица {tab_no[0]}. {caption}", S["cap"]))
    else:
        items.append(Spacer(1, 8))
    story.append(KeepTogether(items))


def load(name: str):
    return json.loads((EVAL / name).read_text(encoding="utf-8"))


def by(rows: list[dict], key: str = "выдача") -> dict[str, dict]:
    return {r[key]: r for r in rows}


def bar_labels(ax, xs, vals, fmt, dy: float = 0.0, size: float = 7.5, color: str = GRAPH) -> None:
    for x, v in zip(xs, vals, strict=True):
        ax.text(x, v + dy, fmt(v), ha="center", va="bottom", fontsize=size, color=color)


# --- данные -------------------------------------------------------------------------------------------------------------
ST = json.loads((ROOT / "docs/data/analytics_stats.json").read_text(encoding="utf-8"))
P5 = json.loads((ROOT / "docs/data/precision5/results.json").read_text(encoding="utf-8"))
ADAPT = json.loads((ROOT / "docs/data/adaptivity_sessions.json").read_text(encoding="utf-8"))
CONTENT, CF, HYBRID, CONTENT_W0 = (load(f"tfidf-{n}.json") for n in ("content", "cf", "hybrid", "content-w0"))
SEQ = load("sequence-full.json")
HIST = by(load("ranker-history.json"), "вариант")
FIRST = by(load("first-cards-final.json")["session"])
GENDER = load("gender.json")
FINAL = load("final-model.json")
SYNTH = load("synth-v2-60000.json")

SEQ_ST, SEQ_SE, SEQ_EX = by(SEQ["static"]), by(SEQ["session"]), by(SEQ["explicit"])
POP = SEQ_ST["базовая: популярность"]
FORM = SEQ_ST["персональная: формула"]
FSAS = SEQ_ST["персональная: формула + SASRec"]
FIN = HIST["сессии + история"]

METHODS = {  # итоговая таблица: популярность, формула, формула + SASRec, итоговая модель
    "Популярность": {"HR": POP["HR@10"], "NDCG": POP["NDCG@10"], "tail": POP["HR@10 в хвосте"],
                     "games": POP["игр в выдачах"], "session": SEQ_SE["базовая: популярность"]["всего из 60"],
                     "s": [SEQ_SE["базовая: популярность"][k] for k in ("карточки 1–10", "карточки 11–30", "карточки 31–60")],
                     "AUC": SEQ_EX["базовая: популярность"]["AUC 4–5★ против 1–2★"]},
    "Формула": {"HR": FORM["HR@10"], "NDCG": FORM["NDCG@10"], "tail": FORM["HR@10 в хвосте"],
                "games": FORM["игр в выдачах"], "session": SEQ_SE["персональная: формула"]["всего из 60"],
                "s": [SEQ_SE["персональная: формула"][k] for k in ("карточки 1–10", "карточки 11–30", "карточки 31–60")],
                "AUC": SEQ_EX["персональная: формула"]["AUC 4–5★ против 1–2★"]},
    "Формула + SASRec": {"HR": FSAS["HR@10"], "NDCG": FSAS["NDCG@10"], "tail": FSAS["HR@10 в хвосте"],
                         "games": FSAS["игр в выдачах"],
                         "session": SEQ_SE["персональная: формула + SASRec"]["всего из 60"],
                         "s": [SEQ_SE["персональная: формула + SASRec"][k]
                               for k in ("карточки 1–10", "карточки 11–30", "карточки 31–60")],
                         "AUC": SEQ_EX["персональная: формула + SASRec"]["AUC 4–5★ против 1–2★"]},
    "Итоговая модель": {"HR": FIN["HR@10"], "NDCG": FIN["NDCG@10"], "tail": FIN["HR@10 в хвосте"],
                        "games": FIN["игр в выдачах"], "session": FIN["сессия: всего из 60"],
                        "s": [FIN[k] for k in ("сессия: карточки 1–10", "сессия: карточки 11–30",
                                               "сессия: карточки 31–60")],
                        "AUC": FIN["AUC 4–5★ против 1–2★"]},
}  # fmt: skip


def adapt_share(sessions, mode, a, b) -> float:
    cards = [c for s in sessions for c in s[mode] if a <= c["position"] <= b]
    return sum(c["match"] >= 1 for c in cards) / len(cards)


ALL_S = ADAPT["sessions"]
COLD_S = [s for s in ALL_S if s["group"] == "cold"]
BUCKETS = [(1, 5), (6, 10), (11, 15), (16, 20)]
AD_TOTAL = {m: sum(c["match"] >= 1 for s in ALL_S for c in s[m]) for m in ("personal", "base")}
SC = ST["sequence_coherence"]
PC = ST["plays_concentration"]
RVP = ST["review_vs_played"]
UGC_STARS = {int(k): v for k, v in ST["ugc_stars"].items()}
PR_STARS = {int(k): v for k, v in ST["player_review_stars"].items()}
UGC_TOTAL = sum(UGC_STARS.values())


def corr(name: str, a: str, b: str) -> float:
    c = ST[name]
    i, j = c["vars"].index(a), c["vars"].index(b)
    return c["matrix"][i][j]


# =====================================================================================================================
# Титул и главное
# =====================================================================================================================
def title_page() -> None:
    story.append(Spacer(1, 1.2 * cm))
    story.append(Paragraph("Во что сыграть дальше?", S["title"]))
    story.append(Paragraph("Аналитика: данные, сигналы игроков, гипотезы и модель", S["h1"]))
    story.append(Paragraph(
        "Команда Crows from HSE · трек 3 «Вовлечение и возвращение» · декабрь 2026. Все числа в документе посчитаны "
        "по нашим данным и сохранённым прогонам; как воспроизвести — в разделе 9.", S["subtitle"]))  # fmt: skip
    story.append(Spacer(1, 0.8 * cm))
    kpis = [
        (f"{num(ST['catalog_games'], 0)}", "игр в каталоге Яндекс Игр"),
        (f"{num(ST['overview'][0]['users'] / 1000, 0)} тыс.", "игроков с историей последних игр"),
        (f"{num(ST['overview'][0]['events'] / 1e6, 1)} млн", "пар «игрок — игра»"),
        (f"{num(UGC_TOTAL / 1e6, 1)} млн", "отзывов с оценкой 1–5★"),
    ]
    kpis2 = [
        (pct(P5["mean"]["model"], 0), f"Precision@5 по протоколу ТЗ против {pct(P5['mean']['catalog'], 0)} "
                                      f"у порядка каталога"),
        (pct(FIN["HR@10"]), f"HR@10 на 2 000 новых игроках против {pct(POP['HR@10'])} у популярного"),
        (f"×{num(FIN['HR@10 в хвосте'] / POP['HR@10 в хвосте'], 1)}", "чаще находит нишевые игры (вне топ-200)"),
        (f"{num(FINAL['card_ms']['p50'], 0)} мс", "на карточку на ноутбуке, без видеокарты"),
    ]  # fmt: skip
    for row in (kpis, kpis2):
        cells = [[Paragraph(v, S["kpi"]), Paragraph(lbl, S["kpil"])] for v, lbl in row]
        t = Table([[c[0] for c in cells], [c[1] for c in cells]], colWidths=[4.15 * cm] * 4)
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("LINEABOVE", (0, 0), (-1, 0), 1.2, colors.HexColor(RED)),
                               ("TOPPADDING", (0, 0), (-1, 0), 6)]))  # fmt: skip
        story.append(t)
        story.append(Spacer(1, 0.5 * cm))
    h2("Главные выводы")
    bullets([
        f"<b>Персональная выдача нужна.</b> Половину всех сыгрываний дают {num(PC['games_for_50'], 0)} игр "
        f"({pct(PC['games_for_50'] / PC['games_with_plays'], 0)} каталога); список популярного показывает всем одни и те "
        f"же 13 игр. Остальные 19 тысяч новичок без подбора не увидит.",
        f"<b>У игроков есть устойчивый вкус, и он виден в содержании игр.</b> Две игры из истории одного игрока похожи "
        f"по описанию в {num(SC['same_player_shuffled']['content_cos'] / SC['random_players']['content_cos'], 1)} раза "
        f"сильнее, чем игры случайных игроков; общий жанр — {pct(SC['same_player_shuffled']['share_genre'], 0)} против "
        f"{pct(SC['random_players']['share_genre'], 0)}.",
        f"<b>Порядок игр важен.</b> Подряд сыгранные игры ещё ближе друг к другу ({num(SC['consecutive']['content_cos'], 3)} "
        f"против {num(SC['same_player_shuffled']['content_cos'], 3)}) — поэтому в модели есть SASRec, он поднимает "
        f"HR@10 с {pct(FORM['HR@10'])} до {pct(FSAS['HR@10'])}.",
        "<b>«Понравится» — это качество игры, а не вкус.</b> Популярность и оценки игр почти не связаны "
        f"(ρ = {num(corr('game_corr', 'plays', 'ugc_mean'), 2)}), вкус по векторам отличает 4–5★ от 1–2★ как монетка; "
        "поэтому к выдаче добавлена отдельная поправка на качество.",
        f"<b>Модель выигрывает у базовой выдачи на всех проверках:</b> протокол ТЗ (Precision@5 "
        f"{pct(P5['mean']['model'], 0)} против {pct(P5['mean']['catalog'], 0)} и {pct(P5['mean']['popularity'], 0)}), "
        f"2 000 реальных игроков, которых она не видела (HR@10 {pct(FIN['HR@10'])} против {pct(POP['HR@10'])}), "
        f"имитация сессии ({num(FIN['сессия: всего из 60'], 2)} «интересно» из 60 против "
        f"{num(METHODS['Популярность']['session'], 2)}) и живые сессии на стенде "
        f"({AD_TOTAL['personal']} попаданий из 300 против {AD_TOTAL['base']}).",
        "<b>Мы проверяли и отклоняли гипотезы:</b> нейросетевые эмбеддинги описаний, крупный SASRec и пол игрока не "
        "дали выигрыша и в модель не вошли. Каждое решение в модели — результат замера, а не вкуса команды.",
    ])  # fmt: skip
    story.append(PageBreak())


def contents() -> None:
    h1("Содержание")
    table([
        ["Раздел", "Что внутри"],
        ["1. Что мы доказываем", "вопросы жюри и где на них ответ"],
        ["2. Данные", "что собрали, сколько, откуда; смещение выборки"],
        ["3. Сигналы игроков: распределения", "истории, отзывы, оценки, длинный хвост"],
        ["4. Связи сигналов", "корреляции на уровне игр и игроков, жанры, порядок игр, «похожие» Яндекса"],
        ["5. Гипотезы и их проверка", "16 гипотез: как проверяли, результат, вердикт"],
        ["6. На чём училась модель и почему это правильно", "разбиение игроков, протоколы, защита от утечки"],
        ["7. Итоговая модель и результаты", "сводная таблица, протокол ТЗ, живые сессии, скорость"],
        ["8. Ограничения", "что эти данные не доказывают"],
        ["9. Как воспроизвести", "команды"],
    ], [6.0, 10.5])  # fmt: skip
    h1("1. Что мы доказываем")
    p("ТЗ оценивает качество подбора (35 баллов) — «содержательное представление игр, учёт обратной связи и корректное "
      "сравнение с базовой выдачей без утечки проверочных меток». Ниже вопросы, которые из этого следуют, и где в "
      "документе ответ.")  # fmt: skip
    table([
        ["Вопрос", "Короткий ответ", "Где"],
        ["Зачем персональная выдача, если есть популярное?", "длинный хвост: популярное показывает 13 игр из 19 548", "3.4, H1"],
        ["На каких сигналах строить представление игр?", "истории игроков сильнее описаний, вместе — лучше всего", "4, H4–H5"],
        ["Есть ли у игрока вкус, который можно выучить?", "да: игры одного игрока похожи в 1,7 раза сильнее случайных", "4.6, H2"],
        ["Почему именно такая модель?", "каждый шаг даёт измеримый прирост; что не дало — убрано", "5"],
        ["Нет ли утечки?", "игроки обучения, реранкера и проверки не пересекаются; метки ТЗ не участвуют в обучении", "6"],
        ["Лучше ли базовой выдачи?", "да, на четырёх независимых проверках", "7"],
        ["Почему игра поднялась после ответа?", "SASRec и реранкер; место до и после считается тем же расчётом", "7.4"],
    ], [5.4, 8.6, 2.5], "Вопросы и ответы.")  # fmt: skip
    story.append(PageBreak())


# =====================================================================================================================
# 2. Данные
# =====================================================================================================================
def data_section() -> None:
    h1("2. Данные")
    p("Все данные публичные: каталог, страницы игр, отзывы и открытые профили игроков на Яндекс Играх, собранные нашим "
      "скрапером 8 декабря 2026 года. Доступа к чужим аккаунтам и внутренним системам Яндекса не было; ТЗ это и "
      "предполагает. Сырые выгрузки (2,2 ГБ) в репозиторий не кладём, модель собрана из них заранее.")  # fmt: skip
    ov = {r["signal"]: r for r in ST["overview"]}
    cat = ST["catalog_games"]
    table([
        ["Источник", "Людей", "Записей", "Игр каталога", "Что это"],
        ["Истории игроков", num(ov["played"]["users"], 0), num(ov["played"]["events"], 0),
         f"{num(ov['played']['games'], 0)} ({pct(ov['played']['games'] / cat, 0)})",
         "до 50 последних игр каждого открытого профиля, с датой"],
        ["Отзывы с оценкой", num(ov["ugc_rating"]["users"], 0), num(ov["ugc_rating"]["events"], 0),
         f"{num(ov['ugc_rating']['games'], 0)} ({pct(ov['ugc_rating']['games'] / cat, 0)})",
         "оценка 1–5★ и текст из Яндекс Отзывов"],
        ["Оценки в профиле", num(ov["player_review"]["users"], 0), num(ov["player_review"]["events"], 0),
         f"{num(ov['player_review']['games'], 0)} ({pct(ov['player_review']['games'] / cat, 0)})",
         "оценка игрока с игровым профилем"],
        ["Таблицы лидеров", num(ov["leaderboard"]["users"], 0), num(ov["leaderboard"]["events"], 0),
         f"{num(ov['leaderboard']['games'], 0)} ({pct(ov['leaderboard']['games'] / cat, 0)})",
         "топ-20 рекордов; через них мы и находили игроков"],
        ["«Похожие игры» Яндекса", "—", num(ov["similar"]["events"], 0), num(ov["similar"]["games"], 0),
         "по 30 «похожих» на каждой странице игры"],
        ["Каталог", "—", num(cat, 0), num(cat, 0), "описание, жанры, теги, оценки, дата выхода"],
    ], [3.3, 2.5, 2.2, 2.6, 5.9], "Что собрано.")  # fmt: skip
    pp = ST["players_profile"]
    h2("Смещение выборки: мы видим активных игроков")
    p(f"Игроков мы находили через таблицы лидеров, поэтому выборка смещена к опытным. У медианного игрока "
      f"{num(pp['games_played_count']['median'], 0)} сыгранных игр и {num(pp['total_play_time_minutes']['median'] / 60, 0)} "
      f"часов на платформе (90-й перцентиль — {num(pp['games_played_count']['p90'], 0)} игр), "
      f"{num(pp['days_on_platform']['median'] / 365, 1)} года стажа. Новичок нашего сервиса будет менее опытным. "
      "Что мы с этим делаем: (1) модель проверяется в режиме холодного старта — без жанров и без истории; "
      "(2) представление игр по описанию работает для любых игр, включая новинки без игроков; (3) реранкер учится и на "
      "сессиях с нуля, и на «вернувшихся» игроках.")  # fmt: skip
    p(
        "Чего в данных нет: явного «неинтересно» к конкретной игре (кроме оценок 1–2★), времени игры по каждой игре и "
        "показов, которые игрок пропустил. Эти пробелы определяют, что модель может и чего не может выучить (раздел 8)."
    )
    story.append(PageBreak())


# =====================================================================================================================
# 3. Распределения
# =====================================================================================================================
def distributions() -> None:
    h1("3. Сигналы игроков: распределения")
    hl, ra = ST["history_len"], ST["reviews_per_author"]
    h2("3.1. Сколько сигналов у одного человека")
    table([
        ["Сигнал на человека", "Медиана", "p10", "p25", "p75", "p90"],
        ["Игр в истории (до 50)", num(hl["median"], 0), num(hl["p10"], 0), num(hl["p25"], 0), num(hl["p75"], 0),
         num(hl["p90"], 0)],
        ["Отзывов у автора", num(ra["median"], 0), num(ra["p10"], 0), num(ra["p25"], 0), num(ra["p75"], 0),
         num(ra["p90"], 0)],
        ["Сыграно игр всего (профиль)", *[num(ST["players_profile"]["games_played_count"][k], 0) for k in
                                          ("median", "p10", "p25", "p75", "p90")]],
        ["Часов на платформе", *[num(ST["players_profile"]["total_play_time_minutes"][k] / 60, 0) for k in
                                 ("median", "p10", "p25", "p75", "p90")]],
    ], [5.5, 2.2, 2.2, 2.2, 2.2, 2.2], "Распределение сигналов на одного пользователя. Максимумы не приводим: в "
       "открытых профилях встречаются явно ошибочные значения (миллионы часов).")  # fmt: skip
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.2))
    hist = ST["history_len_hist"]
    a1.bar(np.arange(0, 50, 2) + 1, hist, width=1.7, color=GRAPH)
    a1.bar([49], [hist[-1]], width=1.7, color=RED)
    a1.set_title("Игр в истории у игрока")
    a1.set_xlabel("игр в истории (обрезано на 50)")
    a1.set_ylabel("игроков")
    a1.text(47.5, hist[-1] * 0.92, "упёрлись\nв лимит 50", ha="right", fontsize=7.5, color=RED)
    b = ST["reviews_per_author_buckets"]
    keys = list(b)
    vals = [b[k] / sum(b.values()) for k in keys]
    a2.bar(keys, vals, color=[RED if k == "1" else GRAPH for k in keys], width=0.6)
    bar_labels(a2, range(len(keys)), vals, lambda v: pct(v, 0), 0.01)
    a2.set_title("Отзывов у одного автора")
    a2.set_ylim(0, 0.8)
    a2.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0%}"))
    figure(fig, "Истории игроков длинные (медиана 44 игры), а отзывы — одиночные: у 65% авторов один отзыв. Поэтому "
           "вкус учим по историям, а отзывы используем для проверки «понравится».")  # fmt: skip

    h2("3.2. Оценки скошены к пятёркам")
    fig, ax = plt.subplots(figsize=(10, 2.9))
    stars = [1, 2, 3, 4, 5]
    u = [UGC_STARS[s] / UGC_TOTAL for s in stars]
    pr_total = sum(PR_STARS.values())
    pr = [PR_STARS[s] / pr_total for s in stars]
    x = np.arange(5)
    ax.bar(x - 0.2, u, 0.38, color=RED, label=f"Яндекс Отзывы ({num(UGC_TOTAL / 1e6, 1)} млн)")
    ax.bar(x + 0.2, pr, 0.38, color=GRAPH, label=f"оценки в профиле игрока ({num(pr_total / 1000, 0)} тыс.)")
    bar_labels(ax, x - 0.2, u, lambda v: pct(v, 0), 0.01, 7)
    bar_labels(ax, x + 0.2, pr, lambda v: pct(v, 0), 0.01, 7)
    ax.set_xticks(x, [f"{s}★" for s in stars])
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0%}"))
    ax.set_ylim(0, 0.75)
    ax.legend(loc="upper left")
    ax.set_title("Распределение оценок 1–5★")
    figure(fig, "Два независимых источника оценок распределены одинаково: около 60% — пятёрки, около 16% — единицы. "
           "Единица — почти единственный явный отрицательный сигнал в данных.")  # fmt: skip
    p(f"Средняя оценка в Отзывах — {num(sum(s * UGC_STARS[s] for s in stars) / UGC_TOTAL, 2)}. "
      "Из-за перекоса «4–5★ против 1–2★» — единственное честное деление на «понравилось / не понравилось»: тройка "
      "встречается редко и неоднозначна.")  # fmt: skip

    h2("3.3. Популярность: длинный хвост")
    fig, ax = plt.subplots(figsize=(10, 3.4))
    curve = PC["curve"]
    xs = np.arange(101)
    ax.plot([0, 100], [0, 1], color=GRAPH_L, lw=1.2, ls=(0, (4, 3)))
    ax.plot(xs, curve, color=RED, lw=2.4)
    for target, n_g in ((0.5, PC["games_for_50"]), (0.8, PC["games_for_80"])):
        xg = 100 * n_g / PC["games_with_plays"]
        ax.plot([xg], [target], "o", color=RED, ms=6, mec="white", mew=1.5, zorder=4)
        ax.text(xg + 2, target - 0.04, f"{pct(target, 0)} сыгрываний — {num(n_g, 0)} игр ({num(xg, 0)}% каталога)",
                fontsize=8, va="top")  # fmt: skip
    ax.text(70, 0.6, "если бы все игры\nиграли одинаково", fontsize=7.5, color=GRAPH_M)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("доля игр, от самых популярных к редким, %")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0%}"))
    ax.set_title("Накопленная доля сыгрываний")
    figure(fig, f"{num(PC['pairs'] / 1e6, 1)} млн пар «игрок — игра» по {num(PC['games_with_plays'], 0)} играм. "
           f"200 самых популярных игр дают только {pct(PC['top200_share'], 0)} сыгрываний, 13 игр списка популярного — "
           f"{pct(PC['top13_share'], 0)}.")  # fmt: skip
    box(f"<b>Вывод для продукта.</b> Популярное покрывает малую часть того, во что люди реально играют: 13 игр из "
        f"списка популярного — это {pct(PC['top13_share'], 0)} сыгрываний. Остальное — длинный хвост, и именно его "
        "должен открывать сервис «во что сыграть дальше». Поэтому главная метрика для нас — не только HR@10, но и "
        "HR@10 «в хвосте» (без 200 самых популярных игр).")  # fmt: skip
    story.append(PageBreak())


# =====================================================================================================================
# 4. Связи сигналов
# =====================================================================================================================
LABELS = {
    "plays": "игроков в историях", "rating_count": "число оценок (каталог)", "rating": "рейтинг (каталог)",
    "ugc_n": "отзывов", "ugc_mean": "средняя оценка (Отзывы)", "ugc_1star": "доля единиц (Отзывы)",
    "pr_mean": "средняя оценка (профили)", "lb_players": "игроков в лидербордах", "similar_in": "раз в «похожих» Яндекса",
    "desc_len": "длина описания", "age_days": "возраст игры", "female_share": "доля девушек среди игроков",
    "games_played": "сыграно игр (профиль)", "play_minutes": "время на платформе", "level": "уровень игрока",
    "platform_days": "стаж на платформе", "history": "игр в истории", "reviews": "оценок в профиле",
    "lb_entries": "мест в лидербордах",
}  # fmt: skip


def heatmap(ax, name: str, size: float = 7) -> None:
    c = ST[name]
    m = np.array(c["matrix"], dtype=float)
    ax.imshow(m, cmap=DIVERGE, vmin=-1, vmax=1)
    labels = [LABELS[v] for v in c["vars"]]
    ax.set_xticks(range(len(labels)), labels, rotation=45, ha="right", fontsize=size)
    ax.set_yticks(range(len(labels)), labels, fontsize=size)
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    for i in range(len(m)):
        for j in range(len(m)):
            if i != j:
                ax.text(j, i, f"{m[i, j]:.2f}".replace("0.", ".").replace("-.", "−."), ha="center", va="center",
                        fontsize=size - 0.8, color="white" if abs(m[i, j]) > 0.55 else GRAPH)  # fmt: skip


def relations() -> None:
    h1("4. Связи сигналов")
    p("Здесь мы проверяем, как сигналы связаны друг с другом — это основание для каждого решения в модели. Связь "
      "считаем ранговой корреляцией Спирмена ρ: она устойчива к длинным хвостам и не требует нормальности. "
      "|ρ| ≥ 0,5 — сильная связь, 0,2–0,5 — умеренная, меньше 0,1 — связи нет.")  # fmt: skip
    h2("4.1. Связи на уровне игры", need=16)
    fig, ax = plt.subplots(figsize=(8.4, 7.0))
    heatmap(ax, "game_corr")
    ax.set_title(f"Спирмен ρ между сигналами игры, {num(ST['game_corr']['n'], 0)} игр каталога")
    figure(fig, "Бордовый — положительная связь, графит — отрицательная, белый — связи нет. Для оценок и доли девушек — "
           "игры, где сигнал есть (не меньше 30 игроков с известным полом).", 15.0)  # fmt: skip
    g = lambda a, b: num(corr("game_corr", a, b), 2)  # noqa: E731
    table([
        ["Пара сигналов", "ρ", "Что это значит", "Решение в модели"],
        ["игроков в историях — средняя оценка", g("plays", "ugc_mean"),
         "популярность и качество почти не связаны", "качество — отдельная поправка, не из популярности"],
        ["игроков в историях — рейтинг каталога", g("plays", "rating"), "то же по рейтингу Яндекса", "—"],
        ["средняя оценка в Отзывах — в профилях", g("ugc_mean", "pr_mean"),
         "два независимых источника согласны в оценке качества", "качество игры — устойчивое свойство, ему можно верить"],
        ["средняя оценка — доля единиц", g("ugc_mean", "ugc_1star"),
         "качество определяется прежде всего единицами", "байесовское среднее и доля единиц как признаки"],
        ["число оценок — отзывов", g("rating_count", "ugc_n"), "это один и тот же сигнал популярности", "берём один"],
        ["игроков в историях — раз в «похожих» Яндекса", g("plays", "similar_in"),
         "«похожие» Яндекса тянутся к популярному", "не годятся как эталон похожести (4.7)"],
        ["число оценок — возраст игры", g("rating_count", "age_days"), "старые игры копят оценки",
         "возраст — признак реранкера, чтобы не путать с качеством"],
        ["доля девушек — рейтинг", g("female_share", "rating"), "слабая, но есть", "доля девушек у игры — признак реранкера"],
        ["длина описания — что угодно", f"≤ {num(max(abs(corr('game_corr', 'desc_len', v)) for v in ST['game_corr']['vars'] if v != 'desc_len'), 2)}",
         "длина описания ничего не предсказывает", "в модель не берём"],
    ], [4.5, 1.0, 5.4, 5.6], "Ключевые связи между сигналами игры.")  # fmt: skip

    h2("4.2. Популярность не предсказывает качество")
    fig, ax = plt.subplots(figsize=(10, 2.9))
    dec = ST["quality_by_pop_decile"]
    xs = [d["decile"] for d in dec]
    ax.plot(xs, [d["ugc_mean"] for d in dec], color=RED, lw=2.2, marker="o", ms=5, label="средняя оценка, Отзывы")
    ax.plot(xs, [d["rating"] for d in dec], color=GRAPH, lw=2.2, marker="o", ms=5, label="рейтинг каталога")
    ax.set_ylim(3, 5)
    ax.set_xticks(xs, [f"{d['decile']}\n≈{num(d['plays'], 0)}" for d in dec], fontsize=7.5)
    ax.set_xlabel("дециль популярности (медиана игроков в историях)")
    ax.set_ylabel("оценка, ★")
    ax.legend(loc="lower right", ncol=2)
    ax.set_title("Оценка игры по децилям популярности")
    figure(fig, "От самых редких игр до самых популярных средняя оценка почти не меняется. Популярная игра не обязательно "
           "хорошая — значит, качество нужно учитывать отдельно от популярности.")  # fmt: skip

    h2("4.3. Связи на уровне игрока", need=14)
    fig, ax = plt.subplots(figsize=(6.4, 5.2))
    heatmap(ax, "player_corr", 7.5)
    ax.set_title(f"Спирмен ρ, {num(ST['player_corr']['n'], 0)} открытых профилей")
    figure(fig, "Длина истории растёт вместе с числом сыгранных игр (ρ = "
           f"{num(corr('player_corr', 'history', 'games_played'), 2)}), уровень — с числом оценок "
           f"({num(corr('player_corr', 'level', 'reviews'), 2)}). Стаж почти ни с чем не связан: давно "
           "зарегистрированный — не значит активный.", 11.5)  # fmt: skip

    h2("4.4. Согласованность сигналов: сыграл ≈ понравилось?")
    table([
        ["Проверка", "Результат", "Вывод"],
        ["Оценки в профиле: игра есть в 50 последних играх автора", pct(RVP["in_history"]),
         "история обрезана 50 играми, поэтому только треть"],
        ["Средняя оценка: сыграл недавно / нет в истории",
         f"{num(RVP['score_played'], 2)} / {num(RVP['score_not_played'], 2)}", "недавно сыгранное оценивают выше"],
        ["Доля 4–5★: сыграл недавно / нет в истории", f"{pct(RVP['pos_played'], 0)} / {pct(RVP['pos_not_played'], 0)}",
         "«сыграл» — слабый положительный сигнал"],
        ["Рекорд в лидерборде: игра есть в истории", pct(ST["lb_vs_played"], 0),
         "рекорд — тоже сигнал интереса; остальное вне 50 последних игр"],
    ], [7.2, 3.3, 6.0], "Насколько согласованы разные сигналы одного игрока.")  # fmt: skip
    p(
        "«Сыграл» — это интерес, но не гарантия, что понравилось: 23% недавно сыгранных игр получили 1–3★. Поэтому мы "
        "разделяем две задачи: «сыграет ли» (учим по историям) и «понравится ли» (проверяем по оценкам 1–5★)."
    )

    h2("4.5. Жанры образуют группы вкуса", need=16)
    gl = ST["genre_lift"]
    m = np.array([[np.nan if v is None else v for v in row] for row in gl["lift"]], dtype=float)
    fig, ax = plt.subplots(figsize=(8.2, 6.6))
    cmap = LinearSegmentedColormap.from_list("lift", [GRAPH, "#FFFFFF", RED])
    ax.imshow(np.log2(np.nan_to_num(m, nan=1.0)), cmap=cmap, vmin=-0.8, vmax=0.8)
    names = [n.replace(" ", " ") for n in gl["genres"]]
    ax.set_xticks(range(len(names)), names, rotation=45, ha="right", fontsize=7.5)
    ax.set_yticks(range(len(names)), names, fontsize=7.5)
    ax.grid(False)
    for i in range(len(m)):
        for j in range(len(m)):
            if i != j:
                ax.text(j, i, num(m[i, j], 2), ha="center", va="center", fontsize=6.8,
                        color="white" if abs(np.log2(m[i, j])) > 0.5 else GRAPH)  # fmt: skip
    ax.set_title("Лифт: во сколько раз чаще играют в жанр B те, кто играет в A")
    for s in ax.spines.values():
        s.set_visible(False)
    figure(fig, "1,0 — независимо, больше — чаще вместе, меньше — реже. Пары: хорроры и приключения (1,56), детские и "
           "для девочек (1,44), боевики и хорроры (1,37). Настольные — отдельная аудитория (0,58 с хоррорами). "
           "«Казуальные» есть у 98% игроков и ничего не говорят о вкусе.", 14.0)  # fmt: skip
    p(
        "Жанры кластеризуются во «вкусы»: экшен-хоррор-приключения, детское-девичье, спокойные настольные. Это "
        "основание для онбординга по жанрам и для того, чтобы профиль учитывал близкие жанры, а не только выбранный. "
        "«Казуальные» на онбординге не дают информации — в имитации сессии мы их не используем как выбор."
    )

    h2("4.6. Порядок игр: подряд сыгранные похожи сильнее всего", need=10)
    sc = SC
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.0))
    names = ["случайные игроки", "один игрок,\nпорядок перемешан", "один игрок,\nподряд"]
    keys = ["random_players", "same_player_shuffled", "consecutive"]
    for ax, metric, title, fmt in (
        (a1, "content_cos", "Сходство описаний (косинус)", lambda v: num(v, 3)),
        (a2, "share_genre", "Доля пар с общим жанром", lambda v: pct(v, 0)),
    ):
        vals = [sc[k][metric] for k in keys]
        ax.bar(range(3), vals, color=[GRAPH_L, GRAPH, RED], width=0.6)
        bar_labels(ax, range(3), vals, fmt, max(vals) * 0.02, 8)
        ax.set_xticks(range(3), names, fontsize=7.5)
        ax.set_ylim(0, max(vals) * 1.25)
        ax.set_title(title)
    figure(fig, f"{num(sc['consecutive']['pairs'] / 1000, 0)} тыс. пар каждого типа. Сходство описаний считаем по "
           "контентной части векторов (TF-IDF+LSA по тексту, жанрам и тегам) — она построена без историй игроков, "
           "поэтому проверка не замкнута сама на себя.")  # fmt: skip
    box(f"<b>Две гипотезы одним замером.</b> (1) У игрока есть вкус: его игры похожи друг на друга в "
        f"{num(sc['same_player_shuffled']['content_cos'] / sc['random_players']['content_cos'], 2)} раза сильнее "
        f"случайных — значит, профиль по понравившимся играм имеет смысл. (2) Порядок несёт информацию сверх вкуса: "
        f"соседние игры ещё ближе ({num(sc['consecutive']['content_cos'], 3)} против "
        f"{num(sc['same_player_shuffled']['content_cos'], 3)}, общий жанр {pct(sc['consecutive']['share_genre'], 0)} "
        f"против {pct(sc['same_player_shuffled']['share_genre'], 0)}) — значит, нужна модель последовательности.")  # fmt: skip

    h2("4.7. «Похожие игры» Яндекса — не эталон похожести")
    ys = ST["yandex_similar"]
    p(f"У каждой игры на странице 30 «похожих», но все они указывают всего на {num(ys['targets'], 0)} игр: "
      f"{num(ys['never_recommended'], 0)} игр каталога ({pct(ys['never_recommended'] / ys['catalog'], 0)}) не "
      f"рекомендуются ни разу, а одна игра стоит в «похожих» у {num(ys['max_indegree'], 0)} других. Общий жанр — только "
      f"у {pct(ys['share_genre'], 0)} пар, сходство описаний {num(ys['content_cos'], 3)} — ниже, чем у двух игр подряд "
      f"в истории одного игрока ({num(sc['consecutive']['content_cos'], 3)}). Это рекомендации с уклоном в популярное "
      f"(ρ с популярностью {num(corr('game_corr', 'plays', 'similar_in'), 2)}), поэтому эталоном мы их не берём: "
      "качество проверяем по тому, во что игроки сыграли на самом деле.")  # fmt: skip

    h2("4.8. Что из этого следует для модели")
    table([
        ["Наблюдение", "Решение"],
        ["Длинный хвост: популярное — 3% сыгрываний", "персональная выдача; метрика «HR@10 в хвосте»"],
        ["Игры одного игрока похожи в 1,7 раза сильнее случайных", "профиль = понравившиеся минус непонравившиеся"],
        ["Соседние игры ещё ближе", "модель последовательности SASRec"],
        ["Истории длинные, отзывы одиночные", "вкус учим по историям, «понравится» проверяем по отзывам"],
        ["Популярность и качество не связаны (ρ ≈ 0)", "отдельная поправка на качество (байесовское среднее оценок)"],
        ["Качество определяется единицами", "доля единиц и распределение оценок как признаки"],
        ["Жанры образуют группы вкуса; «Казуальные» — у всех", "онбординг по жанрам без «Казуальных» как сигнала"],
        ["«Похожие» Яндекса смещены к популярному", "эталон — реальные истории, а не «похожие»"],
    ], [8.0, 8.5], "От наблюдений к решениям.")  # fmt: skip
    story.append(PageBreak())


# =====================================================================================================================
# 5. Гипотезы
# =====================================================================================================================
OK, NO, PART = "✓ да", "✗ нет", "≈ частично"


def hypotheses() -> None:
    h1("5. Гипотезы и их проверка")
    p("Протоколы проверки (подробно — раздел 6): <b>static</b> — по первым 10 играм истории 2 000 новых игроков "
      "предсказываем, во что они сыграли потом (HR@10 — есть ли такая игра в топ-10); <b>сессия</b> — имитация "
      "продукта на 500 игроках: онбординг, 60 карточек, «интересно», если игра есть в истории; <b>оценки</b> — 5 000 "
      "авторов отзывов, AUC «4–5★ выше 1–2★»; <b>ТЗ</b> — Precision@5 на размеченных профилях; <b>живые сессии</b> — "
      "15 сессий на стенде.")  # fmt: skip
    gs = by(GENDER["static"], "выдача")
    gex = by(GENDER["explicit"])
    e5 = {n: load(f"{n}.json") for n in ("multilingual-e5-small-hybrid-w1.0", "multilingual-e5-base-hybrid-w1.0",
                                         "multilingual-e5-small-content-w0", "tfidf+e5-small-hybrid")}  # fmt: skip
    first_nodiv = FIRST["как в master: без разнообразия"]
    first_div = FIRST["персональная"]
    rows = [
        ["№", "Гипотеза", "Как проверяли", "Результат", "Вердикт"],
        ["H1", "Персональная выдача нужна: популярное не покрывает вкусы", "концентрация сыгрываний",
         f"популярное — {pct(PC['top13_share'], 0)} сыгрываний; HR@10 в хвосте у популярного {pct(POP['HR@10 в хвосте'])}", OK],
        ["H2", "У игрока устойчивый вкус, видный в содержании игр", "сходство игр одного игрока и случайных",
         f"косинус {num(SC['same_player_shuffled']['content_cos'], 3)} против {num(SC['random_players']['content_cos'], 3)}", OK],
        ["H3", "Порядок игр несёт информацию", "соседние пары против перемешанных; SASRec в static",
         f"{num(SC['consecutive']['content_cos'], 3)} против {num(SC['same_player_shuffled']['content_cos'], 3)}; "
         f"HR@10 {pct(FORM['HR@10'])} → {pct(FSAS['HR@10'])}", OK],
        ["H4", "Истории игроков сильнее описаний", "static: коллаборативные против контентных",
         f"HR@10 {pct(CF['static'][-1]['HR@10'])} против {pct(CONTENT['static'][-1]['HR@10'])}; в хвосте "
         f"{pct(CF['static'][-1]['HR@10 в хвосте'])} против {pct(CONTENT['static'][-1]['HR@10 в хвосте'])}", OK],
        ["H5", "Гибрид лучше каждого по отдельности", "static и сессия",
         f"HR@10 {pct(HYBRID['static'][-1]['HR@10'])}; сессия {num(HYBRID['session'][-1]['всего из 60'], 2)} против "
         f"{num(CF['session'][-1]['всего из 60'], 2)} и {num(CONTENT['session'][-1]['всего из 60'], 2)}", OK],
        ["H6", "Нейросетевые эмбеддинги описаний (e5) лучше TF-IDF", "те же протоколы, e5-small и e5-base",
         f"гибрид {pct(e5['multilingual-e5-small-hybrid-w1.0']['static'][-1]['HR@10'])} против "
         f"{pct(HYBRID['static'][-1]['HR@10'])}; на одном тексте e5 хуже: "
         f"{pct(e5['multilingual-e5-small-content-w0']['static'][-1]['HR@10'])} против {pct(CONTENT_W0['static'][-1]['HR@10'])}", NO],
        ["H7", "«Неинтересно» должно весить как «интересно»", "подбор веса дизлайка, сессия",
         "6,2 «интересно» из 60 при весе 1,0 против 5,3 при 0,3 (dataset.md)", OK],
        ["H8", "Разнообразие убирает клоны без потерь", "сессия с MMR и без",
         f"клон подряд {pct(first_nodiv['почти клон подряд, %'] / 100)} → {pct(first_div['почти клон подряд, %'] / 100)}; "
         f"«интересно» {num(first_nodiv['всего из 60'], 2)} → {num(first_div['всего из 60'], 2)}", OK],
        ["H9", "Обученный реранкер лучше ручной формулы", "сессия и оценки",
         f"сессия {num(METHODS['Формула']['session'], 2)} → {num(HIST['сессии']['сессия: всего из 60'], 2)}; "
         f"AUC {num(METHODS['Формула']['AUC'], 3)} → {num(HIST['сессии']['AUC 4–5★ против 1–2★'], 3)}", OK],
        ["H10", "«Понравится» — это качество игры, а не вкус", "AUC разных сигналов на 5 000 авторах",
         "вкус по векторам 0,537, по оценкам 0,527; средний рейтинг 0,703; потолок 0,712 (dataset.md)", OK],
        ["H11", "«Сыграет» и «понравится» можно максимизировать вместе", "кривая поправки на качество",
         f"без поправки {num(HIST['сессии + история, без поправки на качество']['сессия: всего из 60'], 2)} «интересно» и "
         f"AUC {num(HIST['сессии + история, без поправки на качество']['AUC 4–5★ против 1–2★'], 3)}; с поправкой "
         f"{num(FIN['сессия: всего из 60'], 2)} и {num(FIN['AUC 4–5★ против 1–2★'], 3)}", NO],
        ["H12", "Пол игрока улучшает выдачу", "три реранкера: без пола, доля девушек у игры, пол игрока",
         f"доля девушек у игры: HR@10 {pct(gs['реранкер без пола']['HR@10'])} → "
         f"{pct(gs['реранкер: доля девушек у игры']['HR@10'])}; пол игрока — без выигрыша "
         f"(AUC {num(gex['реранкер с полом']['AUC 4–5★ против 1–2★'], 3)})", PART],
        ["H13", "Крупный SASRec лучше маленького", "размерность 128 / 3 слоя против 64 / 2",
         "крупный застрял на популярном: 5,7–5,9% HR@10 следующей игры против 19,8% (dataset.md)", NO],
        ["H14", "Вернувшемуся игроку нужен свой режим обучения", "группы «вернувшийся игрок» в реранкере",
         f"static HR@10 {pct(HIST['сессии']['HR@10'])} → {pct(FIN['HR@10'])} при той же поправке, "
         f"AUC {num(HIST['сессии']['AUC 4–5★ против 1–2★'], 3)} → {num(FIN['AUC 4–5★ против 1–2★'], 3)}", OK],
        ["H15", "Персональная выдача выигрывает по протоколу ТЗ", "Precision@5, 5 профилей, 300 игр",
         f"{pct(P5['mean']['model'], 0)} против {pct(P5['mean']['catalog'], 0)} (порядок каталога) и "
         f"{pct(P5['mean']['popularity'], 0)} (популярность), во всех 5 профилях", OK],
        ["H16", "Модель подстраивается внутри живой сессии", "15 сессий на стенде, оценивает агент",
         f"{AD_TOTAL['personal']}/300 против {AD_TOTAL['base']}/300; к 16–20 карточке "
         f"{pct(adapt_share(ALL_S, 'personal', 16, 20), 0)} против {pct(adapt_share(ALL_S, 'base', 16, 20), 0)}", OK],
    ]  # fmt: skip
    table(
        rows,
        [1.1, 4.0, 3.3, 6.2, 1.9],
        "Все гипотезы. Вердикт: ✓ — подтверждена, ✗ — отклонена, ≈ — частично; "
        "12 подтверждены, 3 отклонены, 1 частично.",
    )

    # --- H1–H5: представление игр
    h2("H4–H5. На каких сигналах строить представление игр")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.1))
    labels = ["популярность", "жанры*", "описания", "истории", "гибрид"]
    hr = [
        CONTENT["static"][0]["HR@10"],
        0.593,
        CONTENT["static"][-1]["HR@10"],
        CF["static"][-1]["HR@10"],
        HYBRID["static"][-1]["HR@10"],
    ]  # «жанры» — из docs/dataset.md
    tail = [CONTENT["static"][0]["HR@10 в хвосте"], 0.310, CONTENT["static"][-1]["HR@10 в хвосте"],
            CF["static"][-1]["HR@10 в хвосте"], HYBRID["static"][-1]["HR@10 в хвосте"]]  # fmt: skip
    for ax, vals, title in ((a1, hr, "HR@10"), (a2, tail, "HR@10 в хвосте")):
        ax.bar(range(5), vals, color=[GRAPH_L, GRAPH_M, GRAPH, GRAPH, RED], width=0.62)
        bar_labels(ax, range(5), vals, lambda v: pct(v, 0), 0.01, 7.5)
        ax.set_xticks(range(5), labels, fontsize=7.5)
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0%}"))
        ax.set_title(title)
    figure(fig, "Static, 2 000 новых игроков, одинаковые профиль и ранжирование для всех представлений. Истории игроков "
           "сильнее описаний, особенно в хвосте; гибрид лучше всех по HR@10. *Жанры — из docs/dataset.md.")  # fmt: skip
    p(
        "Описания нужны не меньше историй: у 5% каталога нет ни одного игрока в историях (новинки), и для них работает "
        "только контент. Гибрид берёт лучшее от обоих — поэтому вектор игры = [описание 256 | истории 128]."
    )

    h2("H6. Нейросетевые эмбеддинги описаний — отклонена")
    fig, ax = plt.subplots(figsize=(10, 2.8))
    cats = ["только текст", "текст + жанры и теги", "гибрид с историями"]
    tf = [CONTENT_W0["static"][-1]["HR@10"], CONTENT["static"][-1]["HR@10"], HYBRID["static"][-1]["HR@10"]]
    e5v = [
        e5["multilingual-e5-small-content-w0"]["static"][-1]["HR@10"],
        0.722,
        e5["multilingual-e5-small-hybrid-w1.0"]["static"][-1]["HR@10"],
    ]  # 0,722 — лучший вес, docs/dataset.md
    x = np.arange(3)
    ax.bar(x - 0.2, tf, 0.38, color=RED, label="TF-IDF + LSA (в модели)")
    ax.bar(x + 0.2, e5v, 0.38, color=GRAPH, label="e5-small (нейросеть)")
    bar_labels(ax, x - 0.2, tf, lambda v: num(v, 3), 0.01, 7.5)
    bar_labels(ax, x + 0.2, e5v, lambda v: num(v, 3), 0.01, 7.5)
    ax.set_xticks(x, cats)
    ax.set_ylim(0, 1)
    ax.legend(loc="upper left")
    ax.set_title("HR@10, static")
    figure(fig, "На одном тексте TF-IDF сильнее: игроки идут за конкретными словами (BMW, обби, майнкрафт), которые e5 "
           "сглаживает до общего смысла. В гибриде разницы нет — истории перекрывают вклад e5. Оставили TF-IDF: то же "
           "качество без torch и весов нейросети на стенде.")  # fmt: skip

    h2("H8. Разнообразие: без клонов подряд")
    p(f"Без штрафа за похожесть на последние карточки после одного «интересно» идут серии клонов: «почти клон подряд» — "
      f"{pct(first_nodiv['почти клон подряд, %'] / 100)} карточек. С MMR — {pct(first_div['почти клон подряд, %'] / 100)}, "
      f"разных жанров в первых 10 карточках {num(first_div['жанров в первых 10'], 1)}, а «интересно» не упало "
      f"({num(first_div['всего из 60'], 2)} против {num(first_nodiv['всего из 60'], 2)}). Каталог это требует: 543 игры "
      "начинаются с «Обби», 189 — со «Спрунки».")  # fmt: skip

    h2("H10–H11. «Понравится» и компромисс с «сыграет»")
    trade = [("сессии + история, без поправки на качество", "0"), ("сессии + история, поправка 0.15", "0,15"),
             ("сессии + история, поправка 0.3", "0,3"), ("сессии + история", "0,5")]  # fmt: skip
    fig, ax = plt.subplots(figsize=(10, 3.4))
    xs = [HIST[k]["сессия: всего из 60"] for k, _ in trade]
    ys = [HIST[k]["AUC 4–5★ против 1–2★"] for k, _ in trade]
    ax.plot(xs, ys, color=GRAPH_L, lw=1.2, zorder=1)
    for (_k, lbl), xv, yv in zip(trade, xs, ys, strict=True):
        chosen = lbl == "0,5"
        ax.plot([xv], [yv], "o", ms=9 if chosen else 7, color=RED if chosen else GRAPH, mec="white", mew=1.5, zorder=3)
        ax.annotate(f"поправка {lbl}" + (" — выбрано" if chosen else ""), (xv, yv), xytext=(6, 4),
                    textcoords="offset points", fontsize=7.5, color=RED if chosen else GRAPH)  # fmt: skip
    for name, key, col in (("популярность", "Популярность", GRAPH_L), ("формула", "Формула", GRAPH_M),
                           ("формула + SASRec", "Формула + SASRec", GRAPH_M)):  # fmt: skip
        ax.plot([METHODS[key]["session"]], [METHODS[key]["AUC"]], "s", ms=6, color=col)
        ax.annotate(name, (METHODS[key]["session"], METHODS[key]["AUC"]), xytext=(6, -10),
                    textcoords="offset points", fontsize=7.5, color=GRAPH_M)  # fmt: skip
    ax.set_xlabel("«интересно» из 60 карточек (сессия, 500 игроков)")
    ax.set_ylabel("AUC «понравится»")
    ax.grid(True, axis="both")
    ax.set_title("Компромисс: «сыграет» против «понравится»")
    figure(fig, "Чем сильнее поправка на качество, тем лучше угадываем «понравится» и тем реже — «сыграет». Мы выбрали "
           "точку 0,5: «понравится» почти у потолка, а «интересно» всё ещё на 46% выше популярного.")  # fmt: skip
    p(
        "Почему это правильно для трека: сервис должен не просто угадать, во что человек сыграет, а дать игру, которая "
        "ему понравится и после которой он вернётся. Плохая, но популярная игра — худшая рекомендация для удержания."
    )

    h2("H12–H13. Что не вошло в модель")
    bullets([
        f"<b>Пол игрока</b> — последнее место по важности из 26 признаков. Полезным оказалось свойство аудитории игры — "
        f"доля девушек среди её игроков: HR@10 {pct(gs['реранкер без пола']['HR@10'])} → "
        f"{pct(gs['реранкер: доля девушек у игры']['HR@10'])}. Пол на онбординге не спрашиваем: меньше вопросов и "
        "персональных данных при том же качестве.",
        "<b>Крупный SASRec</b> (размерность 128, 3 слоя) дважды застрял на «популярном»; маленький (64, 2 слоя) "
        "угадывает следующую игру в топ-10 в 19,8% случаев при 0,05% у случайного выбора, считается за 0,4 мс на numpy.",
        "<b>Модель «понравится» на оценках</b> дала 0,712 против 0,704 у байесовского среднего — личный вкус добавляет "
        "к качеству около 0,01, отдельная модель не нужна.",
    ])  # fmt: skip

    h2("Гипотеза на будущее: что даст платформа")
    syn = by(SYNTH["summary"])
    p(f"Сверх данных, доступных нам, мы проверили на откалиброванной симуляции, что даст Яндексу собственный датасет "
      f"платформы (показы, исход игры, возврат). Доля понравившихся игр: популярность {pct(syn['популярность']['понравилась'], 0)}, "
      f"наша модель на публичных данных {pct(syn['сейчас: публичные векторы + «интересно»']['понравилась'], 0)}, с "
      f"сигналом «вернулся через неделю» — {pct(syn['как в #18: возврат через неделю известен сразу']['понравилась'], 0)}. "
      "Это гипотеза для пилота, а не доказанный результат: проверено только в симуляции (docs/synthetic.md).")  # fmt: skip
    story.append(PageBreak())


# =====================================================================================================================
# 6. Обучение
# =====================================================================================================================
def training() -> None:
    h1("6. На чём училась модель и почему это правильно")
    tr = FINAL["training"]
    table([
        ["Часть модели", "На чём учится", "Сколько", "Что предсказывает"],
        ["Векторы описаний (TF-IDF + LSA, 256)", "название, описание, жанры, теги без SEO-шума", "19 548 игр",
         "похожесть игр по содержанию"],
        ["Векторы историй (PureSVD, 128)", "матрица «игрок × игра» обучающих игроков",
         f"{num(FINAL['train_players'], 0)} игроков", "похожесть игр по аудитории"],
        ["SASRec (64, 2 слоя)", "истории обучающих игроков в порядке времени", "110 943 истории",
         "следующую игру по последним"],
        ["Реранкер LightGBM (lambdarank)", "имитация сессий и «вернувшийся игрок» на отдельных игроках",
         f"{num(tr['groups'], 0)} групп, {num(tr['rows'] / 1e6, 1)} млн строк, {FINAL['trees']} деревьев",
         "сыграет ли игрок в кандидата"],
        ["Поправка на качество", "оценки 1–5★ каталога (байесовское среднее)", "17 тыс. игр с оценками",
         "понравится ли игра"],
    ], [4.3, 5.2, 3.5, 3.5], "Части модели и их данные.")  # fmt: skip
    h2("6.1. Разбиение игроков: никто не проверяется на том, на чём учился")
    table([
        ["Группа", "Игроков", "Для чего", "Видит ли модель при обучении"],
        ["Обучающие", num(FINAL["train_players"], 0), "векторы историй, SASRec", "да"],
        ["Игроки реранкера", "5 000", f"обучение реранкера: {num(tr['groups_sessions'], 0)} групп сессий + "
         f"{num(tr['groups_history'], 0)} групп «вернувшегося»", "только реранкер; векторы их не видели"],
        ["Тестовые", "2 000", "static и сессия — все цифры качества", "нет"],
        ["Авторы отзывов", "5 000", "AUC «понравится»", "нет — другое пространство пользователей"],
        ["Профили ТЗ", "5 тестовых", "Precision@5 на 300 играх", "метки не участвуют ни в чём"],
    ], [3.3, 2.2, 6.6, 4.4], "Непересекающиеся группы.", red_rows=(3,))  # fmt: skip
    p("Почему игроки реранкера отдельные: если бы реранкер учился на тех же игроках, что и векторы историй, сходства "
      "кандидатов с их играми были бы «подсмотренными» — модель запомнила бы этих людей, и на новых игроках качество "
      "было бы хуже, чем на обучении. Мы это сделали правильно с самого начала, а «половина игроков реранкера» дала то "
      f"же качество ({pct(HIST['сессии + история, половина игроков']['HR@10'])} против {pct(FIN['HR@10'])}) — значит, "
      "данных ему достаточно.")  # fmt: skip
    h2("6.2. Протоколы: четыре независимые проверки")
    table([
        ["Протокол", "Кто", "Что считаем", "Почему честно"],
        ["static", "2 000 тестовых", "по первым 10 играм — есть ли позже сыгранная в топ-10",
         "проверяем будущее по прошлому одного человека"],
        ["сессия", "500 тестовых", "онбординг и 60 карточек, «интересно», если игра есть в истории",
         "повторяет продукт: профиль обновляется после каждого ответа"],
        ["оценки", "5 000 авторов", "AUC: игры на 4–5★ выше игр на 1–2★", "явные оценки, отдельные люди"],
        ["ТЗ, Precision@5", "5 профилей", "подходящих среди первых 5 из 300", "разметка по правилу, не зависящему от модели"],
        ["живые сессии", "15 персон", "попадания во вкус на стенде", "весь стек: API, база, модель"],
    ], [2.6, 2.4, 5.7, 5.8], "Протоколы проверки.")  # fmt: skip
    h2("6.3. Защита от утечки — по пунктам")
    bullets([
        "<b>Тестовые игроки</b> не участвуют ни в векторах, ни в SASRec, ни в реранкере.",
        "<b>Профиль ТЗ</b> строится по 10 ответам обратной связи; метки 300 проверочных игр не используются при "
        "построении профиля и подборе весов. Тест <font face='DejaVu-Mono'>tests/test_precision5.py</font> проверяет: "
        "другая разметка меняет только Precision, а не выдачу.",
        "<b>Рейтинг как признак</b> — не утечка оценки автора: на играх со 100+ оценками, где одна оценка ничего не "
        "меняет, AUC рейтинга тот же (0,703).",
        "<b>18+</b> убраны из выдачи (в историях их нет: без авторизации их не видно).",
        "<b>Абсолютные числа занижены:</b> несыгранная игра — не обязательно неинтересная, игрок мог её не видеть. Для "
        "сравнения методов между собой это не важно: все методы в одинаковых условиях.",
    ])  # fmt: skip
    h2("6.4. Почему модель не «большая»")
    p("Мы шли маленькими шагами, и каждое изменение проверяли на одних и тех же отложенных игроках всеми протоколами "
      "сразу. Нейросети пробовали там, где они могли помочь: эмбеддинги описаний не дали выигрыша (H6), крупный SASRec "
      "обучался хуже маленького (H13). Итог — цепочка из простых частей, которая работает на CPU за "
      f"{num(FINAL['card_ms']['p50'], 0)} мс, весит {num(sum(FINAL['artifact_bytes'].values()) / 1e6, 0)} МБ и "
      "объясняет каждый выбор. Это совпадает с рекомендацией ТЗ: лёгкая модель без GPU с понятными входами.")  # fmt: skip
    story.append(PageBreak())


# =====================================================================================================================
# 7. Результаты
# =====================================================================================================================
def results() -> None:
    h1("7. Итоговая модель и результаты")
    names = list(METHODS)
    rows = [["Показатель", *names]]
    for lbl, key, fmt in (("HR@10 (2 000 игроков)", "HR", lambda v: pct(v)), ("NDCG@10", "NDCG", lambda v: num(v, 3)),
                          ("HR@10 в хвосте", "tail", lambda v: pct(v)),
                          ("«Интересно» из 60 (сессия)", "session", lambda v: num(v, 2)),
                          ("AUC «понравится»", "AUC", lambda v: num(v, 3)),
                          ("Разных игр в топ-10 у всех", "games", lambda v: num(v, 0))):  # fmt: skip
        rows.append([lbl, *[fmt(METHODS[n][key]) for n in names]])
    table(rows, [4.6, 3.0, 3.0, 3.0, 2.9], "Итоговая модель против более простых вариантов, одни и те же игроки.")
    m, b = METHODS["Итоговая модель"], METHODS["Популярность"]
    bullets([
        f"<b>Против популярного:</b> HR@10 +{num(100 * (m['HR'] - b['HR']), 1)} п. п., в хвосте ×"
        f"{num(m['tail'] / b['tail'], 1)}, «интересно» в сессии +{pct(m['session'] / b['session'] - 1, 0)}, "
        f"«понравится» {num(b['AUC'], 3)} → {num(m['AUC'], 3)}.",
        f"<b>Против формулы + SASRec</b> (вход реранкера): HR@10 чуть ниже ({pct(m['HR'])} против "
        f"{pct(METHODS['Формула + SASRec']['HR'])}) — это цена поправки на качество (H11), зато «понравится» "
        f"{num(METHODS['Формула + SASRec']['AUC'], 3)} → {num(m['AUC'], 3)} и больше «интересно» в сессии.",
        f"<b>Разнообразие:</b> популярное показывает всем одни и те же {num(b['games'], 0)} игр, модель — "
        f"{num(m['games'], 0)} разных.",
    ])  # fmt: skip
    fig, ax = plt.subplots(figsize=(10, 3.0))
    phases = ["карточки 1–10", "11–30", "31–60"]
    x = np.arange(3)
    w = 0.2
    cols = [GRAPH_L, GRAPH_M, GRAPH, RED]
    for i, n in enumerate(names):
        ax.bar(x + (i - 1.5) * w, METHODS[n]["s"], w * 0.92, color=cols[i], label=n)
    ax.set_xticks(x, phases)
    ax.set_ylabel("«интересно»")
    ax.legend(ncol=4, loc="upper left", fontsize=7.5)
    ax.set_ylim(0, 3.4)
    ax.set_title("Имитация сессии: «интересно» по фазам, 500 игроков")
    ratio = METHODS["Итоговая модель"]["s"][2] / METHODS["Популярность"]["s"][2]
    figure(fig, "Выигрыш растёт с каждым ответом: на первых 10 карточках модели близки, к 31–60-й итоговая модель даёт "
           f"в {num(ratio, 2)} раза больше «интересно», чем популярное. Это и есть «учится на ответах».")  # fmt: skip

    h2("7.1. Протокол ТЗ: Precision@5")
    short = {"puzzles": "Головоломки", "race": "Гонки", "action": "Боевики", "for_girls": "Для девочек",
             "horrors": "Хорроры"}  # fmt: skip
    rows = [["Профиль", "Доля подходящих", "Итоговая модель", "Формула", "Популярность", "Порядок каталога"]]
    for pr in P5["profiles"]:
        rows.append([short[pr["profile"]], pct(pr["relevant_share"], 0), pct(pr["model"], 0), pct(pr["formula"], 0),
                     pct(pr["popularity"], 0), pct(pr["catalog"], 0)])  # fmt: skip
    rows.append(["Среднее", "", pct(P5["mean"]["model"], 0), pct(P5["mean"]["formula"], 0),
                 pct(P5["mean"]["popularity"], 0), pct(P5["mean"]["catalog"], 0)])  # fmt: skip
    table(rows, [3.3, 2.7, 2.8, 2.4, 2.6, 2.7], f"Precision@5, проверочный набор 300 игр. Время выдачи p50 "
          f"{num(P5['latency_ms']['p50'], 1)} мс, p95 {num(P5['latency_ms']['p95'], 1)} мс.",
          bold_rows=(len(rows) - 1,))  # fmt: skip
    p("Персональная выдача выигрывает у фиксированного порядка во всех пяти профилях. Формула без реранкера (76%) и "
      "итоговая модель (72%) расходятся на одну карточку из 25 — в пределах шума; реранкер иногда ставит в пятёрку "
      "сильный хит не из жанра (поправка на качество), а разметка ТЗ «строго по жанру» этого не засчитывает. Модель "
      "предлагает гонщику игру про машины с жанром «Симуляторы» — по смыслу попадание, по правилу промах, поэтому "
      "реальная точность не ниже приведённой.")  # fmt: skip

    h2("7.2. Живые сессии на стенде")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.0), sharey=True)
    lbl = [f"{a}–{b}" for a, b in BUCKETS]
    for ax, name, ss in ((a1, "Все 15 сессий", ALL_S), (a2, "9 стартов без жанров", COLD_S)):
        for mode, label, col in (("personal", "наша модель", RED), ("base", "популярное", GRAPH)):
            ys = [adapt_share(ss, mode, a, b) for a, b in BUCKETS]
            ax.plot(lbl, ys, color=col, lw=2.2, marker="o", ms=5)
            ax.text(3.12, ys[-1], f"{label} {pct(ys[-1], 0)}", fontsize=7.5, va="center", color=GRAPH)
        ax.set_title(name)
        ax.set_xlim(-0.2, 4.3)
        ax.set_xlabel("номер карточки")
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0%}"))
    a1.set_ylabel("карточки по вкусу")
    figure(fig, "Живой стенд, 20 карточек на сессию, ответы даёт LLM-агент с заданным вкусом персоны. На первых "
           "карточках модель и популярное равны, дальше модель уходит вперёд; без жанров разница ещё больше.")  # fmt: skip

    h2("7.3. Скорость и ресурсы")
    table([
        ["Что", "Значение", "Где мерили"],
        ["Карточка (кандидаты + реранкер + объяснение)", f"p50 {num(FINAL['card_ms']['p50'], 1)} мс, "
         f"p95 {num(FINAL['card_ms']['p95'], 1)} мс", "MacBook Air (Apple M5, 16 ГБ), 1 000 вызовов"],
        ["SASRec на numpy", f"{num(FINAL['sasrec_ms'], 1)} мс", "там же"],
        ["HTTP: ответ → следующая карточка", "p50 16,8 мс, p95 17,8 мс", "локальный API, 200 запросов"],
        ["Обучение реранкера", f"{num(FINAL['train_seconds'], 0)} с", "там же"],
        ["Модель целиком", f"{num(sum(FINAL['artifact_bytes'].values()) / 1e6, 0)} МБ (архив 42 МБ)", "релиз model-2026-12-12"],
        ["API с моделью в памяти", "263 МиБ", "сервер: 4 vCPU, 7,7 ГБ"],
    ], [6.3, 4.6, 5.6], "Скорость и ресурсы.")  # fmt: skip

    h2("7.4. Пример «почему поднялась»")
    p("Профиль «гонки», ответ «интересно» на «Смертельный Спуск!». До ответа «М5 Асфальт 8: Дикие шашки» стояла "
      "четвёртой, после — первой. Причины видны на панели стенда: SASRec ставит её первой среди игр, в которые идут "
      "после «Смертельного Спуска!»; у реранкера больше всего добавили место по формуле (+0,58), место у SASRec "
      "(+0,49), близость к выбранным жанрам (+0,48) и популярность (+0,38). Место «до» считается тем же расчётом без "
      "последнего ответа, поэтому пример честный и воспроизводится (docs/check-scenario.md).")  # fmt: skip
    story.append(PageBreak())


# =====================================================================================================================
# 8–9
# =====================================================================================================================
def limits_and_repro() -> None:
    h1("8. Ограничения")
    bullets([
        "<b>Выборка смещена к активным игрокам</b> (найдены через лидерборды). Модель проверена и в холодном старте, "
        "но реальный новичок может вести себя иначе.",
        "<b>«Сыграл» — не «понравилось»</b>, а несыгранная игра — не «неинтересно». Абсолютные числа офлайн-метрик "
        "занижены; сравнение методов между собой корректно.",
        "<b>История обрезана 50 играми</b>, нет времени игры по каждой игре и пропущенных показов. Это то, что Яндекс "
        "соберёт у себя, — и по синтетике это главный резерв качества.",
        "<b>Модель не дообучается на игроках стенда:</b> ответы влияют только на выдачу своей сессии.",
        "<b>Precision@5 — 25 решений на метод</b> (5 профилей × 5 позиций): разница в 4 п. п. — одна игра. Тестовые "
        "профили проверяют механику, а не удержание (как и сказано в ТЗ).",
        "<b>Живые сессии оценивает LLM-агент</b> с заданным вкусом — это дополнение к офлайн-протоколам, а не замена "
        "проверки на людях.",
        "<b>Каталог — снимок на 8 декабря 2026</b>; новые игры появятся после пересборки модели.",
    ])  # fmt: skip
    h1("9. Как воспроизвести")
    code("# модель (42 МБ) и протокол ТЗ (~2 с)\n"
         "scripts/model_release.sh fetch model-2026-12-12 artifacts\n"
         "uv run python -m recommender precision5 --artifacts artifacts\n"
         "# static, сессия, оценки — нужны CSV скрапера\n"
         "uv run python -m recommender evaluate --ranker --reviews\n"
         "# статистика сигналов (нужны CSV скрапера) и этот документ\n"
         "uv run --with duckdb python analysis/analytics_stats.py\n"
         "uv run --with matplotlib --with reportlab python analysis/analytics_report.py")  # fmt: skip
    p(
        "Подробности экспериментов — docs/dataset.md, модель простым языком — docs/model.pdf, протокол ТЗ — "
        "docs/precision5.md, живые сессии — docs/adaptivity.pdf, сценарий проверки — docs/check-scenario.md."
    )


def on_page(canvas, doc) -> None:
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor(RED))
    canvas.setLineWidth(0.8)
    canvas.line(2 * cm, 1.35 * cm, A4[0] - 2 * cm, 1.35 * cm)
    canvas.setFont("DejaVu", 7.5)
    canvas.setFillColor(colors.HexColor(GRAPH_M))
    canvas.drawString(2 * cm, 0.95 * cm, "Во что сыграть дальше? · аналитика")
    canvas.drawRightString(A4[0] - 2 * cm, 0.95 * cm, str(doc.page))
    canvas.restoreState()


def main() -> None:
    title_page()
    contents()
    data_section()
    distributions()
    relations()
    hypotheses()
    training()
    results()
    limits_and_repro()
    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.7 * cm,
                            bottomMargin=1.9 * cm, title="Во что сыграть дальше? Аналитика",
                            author="Crows from HSE")  # fmt: skip
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    print(f"→ {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
