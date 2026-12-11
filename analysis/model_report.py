"""PDF про итоговую модель (#34): что делает, как устроена, на чём обучена, как выбирали и чем полезна.

Запуск из корня репо (нужны результаты прогонов в data/eval/: sequence*.json, gender.json, ranker-final.json,
ranker-history.json и final-model.json из analysis/final_model_stats.py):
    uv run --with matplotlib --with reportlab python analysis/model_report.py

Все графики и числа берутся из сохранённых прогонов; то, чего в них нет, — из docs/dataset.md (помечено в коде).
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
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_CENTER  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import cm  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (  # noqa: E402
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "data" / "eval"
OUT = ROOT / "docs" / "model.pdf"
FIG = Path(tempfile.mkdtemp(prefix="model-report-"))

# --- оформление (как в analysis/report.py) ----------------------------------------------------------------------
OURS, BASE, MUTED, ACCENT, GOOD, SEQ = "#2F6FED", "#9AA4B2", "#C9D1DC", "#E8590C", "#2B8A3E", "#7048E8"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
    "axes.titleweight": "bold", "axes.titlesize": 10, "axes.grid": True, "grid.alpha": 0.25,
    "axes.axisbelow": True, "figure.dpi": 200, "savefig.bbox": "tight",
})  # fmt: skip

FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
pdfmetrics.registerFont(TTFont("DejaVu", str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Mono", str(FONT_DIR / "DejaVuSansMono.ttf")))
pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu", boldItalic="DejaVu-Bold")

S = {
    "title": ParagraphStyle("title", fontName="DejaVu-Bold", fontSize=22, leading=27, spaceAfter=10),
    "subtitle": ParagraphStyle("subtitle", fontName="DejaVu", fontSize=11, leading=15, textColor="#555E6B"),
    "h1": ParagraphStyle("h1", fontName="DejaVu-Bold", fontSize=16, leading=20, spaceBefore=6, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="DejaVu-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=5),
    "p": ParagraphStyle("p", fontName="DejaVu", fontSize=9.5, leading=13.5, spaceAfter=5),
    "li": ParagraphStyle("li", fontName="DejaVu", fontSize=9.5, leading=13.5, leftIndent=12, bulletIndent=2),
    "cap": ParagraphStyle("cap", fontName="DejaVu", fontSize=8, leading=10.5, textColor="#555E6B",
                          alignment=TA_CENTER, spaceAfter=10),
    "cell": ParagraphStyle("cell", fontName="DejaVu", fontSize=7.8, leading=10),
    "cellb": ParagraphStyle("cellb", fontName="DejaVu-Bold", fontSize=7.8, leading=10),
    "code": ParagraphStyle("code", fontName="DejaVu-Mono", fontSize=8.5, leading=11.5, leftIndent=10,
                           backColor="#F3F5F8", borderPadding=5, spaceBefore=3, spaceAfter=8),
    "box": ParagraphStyle("box", fontName="DejaVu", fontSize=9.5, leading=13.5, backColor="#EEF3FF",
                          borderColor="#2F6FED", borderWidth=0.6, borderPadding=7, spaceBefore=4, spaceAfter=10),
    "warn": ParagraphStyle("warn", fontName="DejaVu", fontSize=9.5, leading=13.5, backColor="#FFF4E6",
                           borderColor="#E8590C", borderWidth=0.6, borderPadding=7, spaceBefore=4, spaceAfter=10),
}  # fmt: skip

story: list = []
fig_no = [0]


def num(x: float, digits: int = 1) -> str:
    """Число по-русски, половина округляется вверх, как в docs/dataset.md: 0,5815 → 0,582."""
    q = Decimal(str(x)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f"{q:,.{digits}f}".replace(",", " ").replace(".", ",")


def pct(x: float, digits: int = 1) -> str:
    return num(100 * x, digits) + "%"


def h1(t):
    story.append(Paragraph(t, S["h1"]))


def h2(t):
    story.append(Paragraph(t, S["h2"]))


def p(t):
    story.append(Paragraph(t, S["p"]))


def box(t, style: str = "box"):
    story.append(Paragraph(t, S[style]))


def bullets(items):
    for it in items:
        story.append(Paragraph(it, S["li"], bulletText="•"))
    story.append(Spacer(1, 4))


def plain(items):
    for it in items:
        story.append(Paragraph(it, S["li"]))
    story.append(Spacer(1, 4))


def code(t):
    story.append(Paragraph(t.replace("\n", "<br/>").replace("  ", "&nbsp;&nbsp;"), S["code"]))


def figure(fig, caption: str, width_cm: float = 16.0):
    fig_no[0] += 1
    path = FIG / f"fig{fig_no[0]:02d}.png"
    fig.savefig(path)
    plt.close(fig)
    w, h = fig.get_size_inches()
    img = Image(str(path), width=width_cm * cm, height=width_cm * cm * h / w)
    story.append(KeepTogether([img, Paragraph(f"Рис. {fig_no[0]}. {caption}", S["cap"])]))


def table(rows: list[list], widths: list[float], header: bool = True, bold_rows: tuple[int, ...] = ()):
    data = [
        [Paragraph(str(c), S["cellb"] if (header and i == 0) or i in bold_rows else S["cell"]) for c in r]
        for i, r in enumerate(rows)
    ]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1 if header else 0)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D5DBE3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAEFF6")))
    for i in bold_rows:
        style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#EEF3FF")))
    t.setStyle(TableStyle(style))
    story.append(t)
    story.append(Spacer(1, 8))


def load(name: str):
    return json.loads((EVAL / name).read_text(encoding="utf-8"))


def value_labels(ax, xs, vals, fmt, dy: float = 0.0):
    for x, v in zip(xs, vals, strict=True):
        ax.text(x, v + dy, fmt(v), ha="center", va="bottom", fontsize=7.5)


# --- результаты прогонов ---------------------------------------------------------------------------------------
SEQ_FULL = load("sequence-full.json")  # #24: популярность, формула, формула + SASRec, реранкер с SASRec
HISTORY = {r["вариант"]: r for r in load("ranker-history.json")}  # #26: итоговый реранкер и его варианты
RECALL = {r["метод"]: r for r in load("sequence.json")}  # #24: полнота 300 кандидатов
FINAL = load("final-model.json")  # analysis/final_model_stats.py
GENDER = load("gender.json")  # #16
RANKER12 = load("ranker-final.json")  # #12


def by(rows: list[dict], key: str = "выдача") -> dict[str, dict]:
    return {r[key]: r for r in rows}


SF = {k: by(v) for k, v in SEQ_FULL.items() if k in ("static", "session", "explicit")}
FINAL_ROW = HISTORY["сессии + история"]


def method(name: str) -> dict[str, float]:
    """Показатели метода из #24 или итоговой модели (#26) в одном виде."""
    if name == "final":
        r = FINAL_ROW
        return {
            "HR@10": r["HR@10"], "NDCG@10": r["NDCG@10"], "tail": r["HR@10 в хвосте"], "games": r["игр в выдачах"],
            "s1": r["сессия: карточки 1–10"], "s2": r["сессия: карточки 11–30"], "s3": r["сессия: карточки 31–60"],
            "session": r["сессия: всего из 60"], "AUC": r["AUC 4–5★ против 1–2★"],
            "clones": r["сессия: почти клон подряд, %"],
        }  # fmt: skip
    st, se, ex = SF["static"][name], SF["session"][name], SF["explicit"][name]
    return {
        "HR@10": st["HR@10"], "NDCG@10": st["NDCG@10"], "tail": st["HR@10 в хвосте"], "games": st["игр в выдачах"],
        "s1": se["карточки 1–10"], "s2": se["карточки 11–30"], "s3": se["карточки 31–60"],
        "session": se["всего из 60"], "AUC": ex["AUC 4–5★ против 1–2★"], "clones": se["почти клон подряд, %"],
    }  # fmt: skip


POP = method("базовая: популярность")
FORMULA = method("персональная: формула")
FORMULA_SEQ = method("персональная: формула + SASRec")
OURS_M = method("final")
CARD_MS = FINAL["card_ms"]
SIZE_MB = sum(FINAL["artifact_bytes"].values()) / 1e6


# --- 0. титул ----------------------------------------------------------------------------------------------------
def title_page():
    story.append(Spacer(1, 2.5 * cm))
    story.append(Paragraph("Во что сыграть дальше?", S["title"]))
    story.append(Paragraph("Итоговая модель рекомендаций: что делает, как устроена, почему такая", S["subtitle"]))
    story.append(Spacer(1, 0.4 * cm))
    story.append(Paragraph("Команда Crows from HSE · трек 3 «Вовлечение и возвращение» · декабрь 2026", S["subtitle"]))
    story.append(Spacer(1, 1.0 * cm))
    box(
        "<b>Коротко.</b> Модель показывает по одной игре и после каждого ответа «интересно / неинтересно» "
        "подбирает следующую. Она обучена только на публичных данных Яндекс Игр. Проверка — на 2 000 игроках, "
        "которых модель никогда не видела:"
        f"<br/>• по 10 сыгранным играм в первых 10 рекомендациях есть игра, в которую человек потом "
        f"действительно сыграл, у <b>{pct(OURS_M['HR@10'])}</b> игроков — против {pct(POP['HR@10'])} у списка "
        "популярного;"
        f"<br/>• среди нишевых игр (вне 200 самых популярных) — у {pct(OURS_M['tail'])} против "
        f"{pct(POP['tail'])}, почти в 4 раза чаще;"
        f"<br/>• за сессию из 60 карточек находит <b>на {pct(OURS_M['session'] / POP['session'] - 1, 0)} больше</b> "
        "интересных игр, чем популярное;"
        f"<br/>• карточка считается за <b>{num(CARD_MS['p50'], 0)} мс</b> на обычном ноутбуке, без видеокарты."
    )
    p("<b>Что внутри</b>")
    plain([
        "1. Что делает модель — и как это выглядит на примере.",
        "2. Итоговая модель на одной странице.",
        "3. На каких данных она обучена и почему без «подглядывания».",
        "4. Как устроен каждый шаг — простыми словами.",
        "5. Как мы проверяем качество: что значит каждая цифра.",
        "6. Результаты итоговой модели.",
        "7. Как мы её выбирали: история улучшений, что пробовали и отвергли.",
        "8. «Сыграет» или «понравится» — главный компромисс.",
        "9. Чем модель полезна: игроку, платформе, в эксплуатации.",
        "10. Ограничения и что дальше.",
        "11. Словарь терминов.",
    ])  # fmt: skip
    story.append(PageBreak())


# --- 1. что делает -----------------------------------------------------------------------------------------------
def what_it_does():
    h1("1. Что делает модель")
    p(
        "Задача трека — сервис «Во что сыграть дальше?»: игрок видит <b>одну игру за раз</b> (название, описание, "
        "жанры, картинку и кнопку «Играть») и отвечает «интересно» или «неинтересно». После каждого ответа "
        "сервис должен показать игру, которая с большей вероятностью понравится. Перед первой карточкой игрок "
        "может выбрать любимые жанры, а может и пропустить этот шаг."
    )
    p(
        "Модель — это «мозг» сервиса: по всем ответам игрока и выбранным жанрам она решает, какую игру "
        "из 19,5 тыс. показать следующей. Она не хранит ничего о человеке между сессиями и не спрашивает "
        "ничего, кроме жанров и ответов."
    )
    h2("Как это выглядит")
    demo = FINAL["demo"]["cards"]
    p(
        "Ниже — настоящая сессия итоговой модели. Игрок выбрал на старте «Гоночные игры» и «Головоломки», но на "
        "деле ему интересны только гонки и игры про машины: так он и отвечает. Колонка «Почему» — подсказка, "
        "которую сервис может показать под карточкой."
    )
    rows = [["№", "Игра", "Жанры", "Ответ", "Почему показали"]]
    for i, c in enumerate(demo, 1):
        because = f"похожа на «{c['because']}»" if c["because"] else "—"
        rows.append([str(i), c["title"], ", ".join(c["genres"]), "интересно" if c["like"] else "неинтересно", because])
    table(rows, [0.8, 4.6, 3.7, 2.6, 4.8])
    first, last = demo[:4], demo[4:]
    p(
        f"Что видно: на первых карточках модель проверяет оба выбранных направления и соседние (боевик, "
        f"головоломка) — «интересно» {sum(c['like'] for c in first)} из {len(first)}. Дальше она уже знает, что "
        f"нравится, и попадает чаще — {sum(c['like'] for c in last)} из {len(last)}, причём находит игру про дрифт "
        "на BMW, у которой даже нет жанра «гонки»: модель находит её по сходству с понравившейся «М5 Асфальт 8». "
        "Подряд похожие игры не идут — это отдельное правило разнообразия."
    )
    story.append(PageBreak())


# --- 2. на одной странице ----------------------------------------------------------------------------------------
def pipeline_diagram():
    fig, ax = plt.subplots(figsize=(10, 4.0))
    ax.axis("off")
    ax.set_xlim(0, 10)
    ax.set_ylim(-0.75, 3.3)
    steps = [
        (0.05, "Ответы", "жанры на старте,\n«интересно» и\n«неинтересно»\nпо порядку", MUTED),
        (1.72, "Профиль", "точка вкуса:\nближе к лайкам,\nдальше от\nдизлайков", "#EEF3FF"),
        (3.39, "Кандидаты", "формула + SASRec:\n300 лучших\nиз 19 548 игр", "#EEF3FF"),
        (5.06, "Реранкер", "LightGBM,\n26 признаков,\nставит лучших\nнаверх", "#EEF3FF"),
        (6.73, "Качество", "плюс поправка\nна оценки игры\n(байесовское\nсреднее)", "#EEF3FF"),
        (8.40, "Карточка", "разнообразие:\nне клон и не тот\nже разработчик;\n«похожа на …»", "#E6F4EA"),
    ]  # fmt: skip
    for x, head, body, fc in steps:
        ax.add_patch(FancyBboxPatch((x, 0.6), 1.5, 2.55, boxstyle="round,pad=0.04", fc=fc, ec=OURS, lw=1.1))
        ax.text(x + 0.75, 2.82, head, ha="center", fontsize=9.5, fontweight="bold")
        ax.text(x + 0.75, 1.72, body, ha="center", va="center", fontsize=7.5)
    for x in (1.57, 3.24, 4.91, 6.58, 8.25):
        ax.add_patch(FancyArrowPatch((x, 1.85), (x + 0.15, 1.85), arrowstyle="-|>", mutation_scale=11, color=OURS))
    ax.annotate(
        "", xy=(0.8, 0.5), xytext=(9.15, 0.5),
        arrowprops=dict(arrowstyle="-|>", color=ACCENT, lw=1.2, connectionstyle="arc3,rad=-0.12"),
    )  # fmt: skip
    ax.text(5.0, -0.7, "ответ на карточку добавляется к ответам — и всё считается заново", ha="center",
            color=ACCENT, fontsize=8)  # fmt: skip
    figure(fig, "Путь одной карточки. Всё, что справа от «Ответов», занимает около 9 мс на ноутбуке.")


def one_page():
    h1("2. Итоговая модель на одной странице")
    p(
        "Модель — это цепочка из нескольких шагов. Каждый следующий шаг точнее и дороже предыдущего, поэтому "
        "дорогие шаги работают только с небольшим числом игр, которые отобрали дешёвые."
    )
    pipeline_diagram()
    table([
        ["Шаг", "Что делает", "Зачем", "На чём обучен"],
        ["Векторы игр", "превращают каждую игру в 384 числа так, что похожие игры получают близкие числа",
         "чтобы «похожесть» можно было считать за доли миллисекунды", "описания, жанры и теги; истории 112 тыс. игроков"],
        ["Профиль и формула", "складывают векторы понравившихся игр, вычитают непонравившиеся, добавляют популярность",
         "быстро отсеять 19 тыс. явно неподходящих игр", "веса подобраны на отложенных игроках"],
        ["SASRec", "по порядку понравившихся игр угадывает, во что играют следующим",
         "ловит «после X люди идут в Y» — то, чего не видят векторы", "110 943 истории игроков в порядке времени"],
        ["Реранкер LightGBM", "переставляет 300 кандидатов по 26 признакам",
         "учесть сразу всё: похожесть, дизлайки, жанры, свойства игры, ход сессии",
         "5 000 отдельных игроков: имитация сессий и «вернувшийся игрок»"],
        ["Поправка на качество", "поднимает игры с хорошими оценками",
         "«сыграет» ≠ «понравится»; понравится ли — в основном качество игры", "оценки 1–5★ из каталога"],
        ["Разнообразие", "не даёт показать подряд клоны и игры одного разработчика",
         "без него после одного лайка идут пять дрифтов на BMW подряд", "подобрано на имитации сессии"],
    ], [2.6, 5.0, 4.8, 4.1])  # fmt: skip
    box(
        "<b>Почему не одна большая нейросеть.</b> Нейросети мы пробовали там, где они могли помочь: нейросетевые "
        "векторы описаний не дали выигрыша, а крупный SASRec обучался хуже маленького (раздел 7). Маленький SASRec "
        "в модели остался и работает без видеокарты. Цепочка из простых частей при этом быстрая, понятная и "
        "проверяется по частям: про каждый шаг известно, сколько он даёт."
    )
    story.append(PageBreak())


# --- 3. данные ---------------------------------------------------------------------------------------------------
def split_diagram():
    fig, ax = plt.subplots(figsize=(10, 3.3))
    ax.axis("off")
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 3.3)

    def node(x, y, w, h, title, body, fc):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.04", fc=fc, ec="#5C6470", lw=0.9))
        ax.text(x + w / 2, y + h - 0.25, title, ha="center", va="top", fontsize=8.5, fontweight="bold")
        ax.text(x + w / 2, y + h / 2 - 0.2, body, ha="center", va="center", fontsize=7.3)

    node(0.1, 1.15, 2.0, 1.2, "119 тыс. игроков", "до 50 последних игр\nу каждого,\n4,4 млн отметок", MUTED)
    node(3.0, 2.25, 2.4, 0.95, "≈112 тыс. — обучение", "векторы игр и SASRec", "#EEF3FF")
    node(3.0, 1.2, 2.4, 0.95, "5 000 — реранкер", "имитация сессий\nи «вернувшийся игрок»", "#EEF3FF")
    node(3.0, 0.15, 2.4, 0.95, "2 000 — проверка", "модель их не видит", "#E6F4EA")
    for y in (2.72, 1.67, 0.62):
        ax.add_patch(FancyArrowPatch((2.15, 1.75), (2.95, y), arrowstyle="-|>", mutation_scale=10, color="#5C6470"))
    node(
        6.2,
        1.85,
        3.7,
        1.3,
        "Каталог: 19 548 игр",
        "описания, жанры, теги, разработчик,\nоценки 1–5★, дата выхода\n(без 18+)",
        MUTED,
    )
    node(
        6.2,
        0.15,
        3.7,
        1.4,
        "2,3 млн отзывов со звёздами",
        "5 000 авторов — только проверка\n«понравится»; в обучение\nне идут",
        "#E6F4EA",
    )
    figure(
        fig,
        "Кто на чём учится. Три группы игроков не пересекаются: модель проверяется только на тех, кого не видела "
        "ни одна её часть. Отзывы используются только для проверки.",
    )


def data_section():
    h1("3. На каких данных обучена модель")
    p(
        "Все данные — публичные: мы собрали их сами через открытый API Яндекс Игр (скрапер в папке "
        "<font face='DejaVu-Mono'>scraper/</font>). Ничего закрытого у Яндекса мы не брали."
    )
    table([
        ["Данные", "Сколько", "Для чего в модели"],
        ["Каталог игр", "21 089 собрано, 20 446 в каталоге, 19 548 без 18+",
         "описания, жанры и теги → «похожесть по смыслу»; оценки 1–5★ → качество игры; разработчик → разнообразие"],
        ["Истории игроков", "119 тыс. игроков, до 50 последних игр, 4,4 млн отметок",
         "«в эти игры играют одни и те же люди» → векторы; порядок игр → SASRec; метки «сыграл» для реранкера"],
        ["Пол по имени в профиле", "56% игроков с распознанным полом",
         "только доля девушек среди игроков каждой игры; пол самого игрока модель не спрашивает"],
        ["Отзывы со звёздами", "2,3 млн", "только проверка: отличает ли модель игры на 4–5★ от игр на 1–2★"],
    ], [3.3, 4.5, 8.7])  # fmt: skip
    split_diagram()
    h2("Почему без «подглядывания»")
    p(
        "Главная ловушка в рекомендациях — <b>утечка</b>: если модель при обучении видела тех же игроков, на которых "
        "её потом проверяют, цифры выходят красивыми, но в жизни не повторяются. Поэтому игроки разделены "
        "на три группы, и каждая часть модели учится только на своей:"
    )
    bullets([
        "<b>≈112 тыс.</b> — векторы игр и SASRec. Это «память» модели о том, что во что играют.",
        "<b>5 000</b> — реранкер. Для них похожести считаются по векторам, обученным <i>без</i> них, — так же, как "
        "для нового игрока в жизни. Иначе реранкер привык бы к «слишком точным» похожестям.",
        "<b>2 000</b> — только проверка. Все цифры в этом документе — на них.",
        "<b>Отзывы</b> — отдельные люди (авторы отзывов), в обучение не попадают вовсе.",
    ])  # fmt: skip
    story.append(PageBreak())


# --- 4. как устроена -------------------------------------------------------------------------------------------
NAMES = {
    "formula_rank": "место в формуле", "formula": "оценка формулы",
    "seq_rank": "место у SASRec", "seq_score": "оценка SASRec",
    "pop": "популярность", "rating": "рейтинг", "log_rating_count": "число оценок", "age_days": "возраст игры",
    "has_cf": "есть история игроков", "item_female_share": "доля девушек среди игроков",
    "cf_like_mean": "похожесть на «интересно» (истории)", "cf_like_max": "макс. похожесть на «интересно» (истории)",
    "ct_like_mean": "похожесть на «интересно» (описание)", "ct_like_max": "макс. похожесть на «интересно» (описание)",
    "cf_dis_mean": "похожесть на «неинтересно» (истории)", "cf_dis_max": "макс. похожесть на «неинтересно» (истории)",
    "ct_dis_mean": "похожесть на «неинтересно» (описание)", "ct_dis_max": "макс. похожесть на «неинтересно» (описание)",
    "seed_sim": "близость к выбранным жанрам", "in_genres": "из выбранного жанра",
    "liked_genre_share": "доля «интересно» с общим жанром", "n_liked": "сколько «интересно»",
    "n_disliked": "сколько «неинтересно»", "step": "номер карточки", "recent_max_sim": "похожесть на недавние",
    "same_dev_last": "тот же разработчик подряд",
}  # fmt: skip
GROUPS = {
    "Формула": ["formula", "formula_rank"],
    "SASRec: порядок игр": ["seq_score", "seq_rank"],
    "Похожесть на «интересно»": ["cf_like_mean", "cf_like_max", "ct_like_mean", "ct_like_max", "liked_genre_share"],
    "Свойства игры": ["pop", "rating", "log_rating_count", "age_days", "has_cf", "item_female_share"],
    "Выбранные жанры": ["seed_sim", "in_genres"],
    "Похожесть на «неинтересно»": ["cf_dis_mean", "cf_dis_max", "ct_dis_mean", "ct_dis_max"],
    "Ход сессии и повторы": ["n_liked", "n_disliked", "step", "recent_max_sim", "same_dev_last"],
}  # fmt: skip


def importance_chart():
    imp = {r["признак"]: r["доля важности"] for r in FINAL["importance"]}
    assert set(imp) == {f for fs in GROUPS.values() for f in fs}, "группы должны покрывать все признаки"
    groups = sorted(((g, sum(imp[f] for f in fs)) for g, fs in GROUPS.items()), key=lambda x: -x[1])
    top = sorted(imp.items(), key=lambda x: -x[1])[:12]
    fig, axes = plt.subplots(2, 1, figsize=(8, 6.6), gridspec_kw={"height_ratios": [7, 12]})
    for ax, items, color, title in (
        (axes[0], groups, OURS, "По группам признаков"),
        (axes[1], [(NAMES[f], v) for f, v in top], SEQ, "12 главных признаков"),
    ):
        y = np.arange(len(items))[::-1]
        bars = ax.barh(y, [v for _, v in items], color=color, height=0.65)
        ax.set_yticks(y, [n for n, _ in items], fontsize=7.8)
        ax.grid(axis="y", visible=False)
        ax.set_xlim(0, max(v for _, v in items) * 1.18)
        ax.xaxis.set_major_formatter(lambda v, _: pct(v, 0))
        ax.set_title(title)
        for b in bars:
            ax.text(b.get_width(), b.get_y() + b.get_height() / 2, " " + pct(b.get_width(), 1), va="center",
                    fontsize=7.3)  # fmt: skip
    figure(
        fig,
        "На что смотрит реранкер: доля каждого признака в качестве модели. Он опирается на отбор формулы и "
        "SASRec и уточняет его похожестью на лайки, свойствами игры и выбранными жанрами.",
    )


def recall_chart():
    items = [
        ("популярность", RECALL["популярность"]["полнота 300 кандидатов"], BASE),
        ("формула", RECALL["формула"]["полнота 300 кандидатов"], MUTED),
        ("SASRec отдельно", RECALL["SASRec"]["полнота 300 кандидатов"], SEQ),
        ("формула + 2 · SASRec", RECALL["формула + 2.0·SASRec"]["полнота 300 кандидатов"], OURS),
    ]
    fig, ax = plt.subplots(figsize=(7.5, 2.4))
    y = np.arange(len(items))[::-1]
    bars = ax.barh(y, [v for _, v, _ in items], color=[c for *_, c in items], height=0.6)
    ax.set_yticks(y, [n for n, *_ in items])
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, 0.6)
    ax.xaxis.set_major_formatter(lambda v, _: pct(v, 0))
    for b in bars:
        ax.text(b.get_width(), b.get_y() + b.get_height() / 2, " " + pct(b.get_width(), 1), va="center", fontsize=8)
    ax.set_title("Какая доля будущих игр игрока попадает в 300 кандидатов")
    figure(
        fig,
        "Полнота отбора кандидатов (2 000 игроков, по 10 сыгранным играм). Чего нет среди 300 кандидатов, "
        "реранкер не покажет никогда, поэтому отбор — потолок для всей модели. SASRec поднял его впервые.",
    )


def how_it_works():
    h1("4. Как устроен каждый шаг")
    h2("4.1. Векторы игр: «координаты» каждой игры")
    p(
        "Компьютеру нужно как-то понимать, что «Дрифт на BMW» похож на «Уличные гонки», а не на «Три в ряд». Для "
        "этого каждая игра превращается в набор из 384 чисел — <b>вектор</b>. Похожие игры получают близкие "
        "векторы. Вектор складывается из двух половин:"
    )
    bullets([
        "<b>По описанию, жанрам и тегам — 256 чисел.</b> Считаем, какие слова важны для игры: слово весит больше, "
        "если оно часто встречается в её описании и редко в остальных (метод TF-IDF). Добавляем жанры и теги и "
        "сжимаем всё до 256 чисел (LSA). Эта половина работает даже для новой игры, в которую ещё никто не играл.",
        "<b>По историям игроков — 128 чисел.</b> Таблица «игрок × игра» из 4,4 млн отметок раскладывается на "
        "множители (PureSVD): игры, в которые играют одни и те же люди, получают близкие числа. На наших данных "
        "это самый сильный сигнал: он знает, что в «Дрифт на BMW» играют любители гонок, даже без слова «гонки».",
    ])  # fmt: skip
    p("Векторы считаются один раз при сборке модели (около 10 секунд) и в сессии не меняются.")
    h2("4.2. Профиль игрока и формула")
    p(
        "Профиль — тоже вектор, точка «вкуса» игрока в тех же координатах. Каждый ответ сдвигает её: «интересно» "
        "тянет к игре, «неинтересно» отталкивает. Если игрок выбрал жанры, старт — среднее 50 самых популярных "
        "игр этих жанров; если пропустил — профиль пустой, и первые карточки — популярные игры."
    )
    code(
        "профиль = старт по жанрам + среднее «интересно» − среднее «неинтересно»\n"
        "формула = похожесть игры на профиль + 1,0 · log(популярность)"
    )
    p(
        "Популярность в формуле — не уступка: на этих данных она сильный сигнал, а логарифм не даёт ей задавить "
        "всё остальное. Веса подобраны на отложенных игроках."
    )
    h2("4.3. SASRec: «что играют после этого»")
    p(
        "Векторы смотрят на историю как на <i>набор</i> игр. Но порядок тоже важен: после одной игры люди часто идут "
        "в определённую другую. <b>SASRec</b> — небольшая нейросеть-трансформер, родственница моделей, которые "
        "подсказывают следующее слово на клавиатуре телефона. Только здесь «слова» — игры: по последовательности "
        "понравившихся игр она оценивает, какая игра будет следующей."
    )
    bullets([
        "Обучена на 110 943 историях игроков в порядке времени: по последним играм угадывать следующую.",
        "Угадывает следующую игру в топ-10 в 19,8% случаев — при случайном выборе было бы 0,05%.",
        "Маленькая: 64 числа на игру, 2 слоя. В сервисе работает на чистом numpy, без видеокарты и без "
        f"библиотеки torch: {num(FINAL['sasrec_ms'], 1)} мс на вызов, 5 МБ весов.",
    ])  # fmt: skip
    h2("4.4. Отбор кандидатов")
    p(
        "Формула и SASRec вместе отбирают 300 кандидатов из 19 548 игр. Их оценки приводятся к одной шкале, и у "
        "SASRec вес вдвое больше:"
    )
    code("отбор = z(формула) + 2 · z(SASRec)     z — «сколько стандартных отклонений от среднего»")
    recall_chart()
    h2("4.5. Реранкер: обученная модель выбора")
    p(
        "300 кандидатов переставляет <b>LightGBM</b> — градиентный бустинг. Это сотни небольших деревьев решений "
        "вида «если похожесть на лайки высокая и игра из выбранного жанра — плюс столько-то»; каждое следующее "
        f"дерево исправляет ошибки предыдущих. В итоговой модели — {FINAL['trees']} деревьев. Режим "
        "<i>lambdarank</i> учит не угадывать число, а правильно <i>упорядочивать</i> список: игры, в которые "
        "человек сыграл, — выше остальных."
    )
    p("<b>На чём учится.</b> На 5 000 отдельных игроках, двумя видами примеров:")
    tr = FINAL["training"]
    bullets([
        f"<b>Имитация сессии</b> ({num(tr['groups_sessions'], 0)} выдач): игрок выбирает два любимых жанра и "
        "листает 60 карточек; «интересно» — если игра есть в его истории.",
        f"<b>«Вернувшийся игрок»</b> ({num(tr['groups_history'], 0)} выдач): первые 1, 3, 5, 10 или 15 игр истории "
        "считаем понравившимися — так выглядит человек, который уже играл и вернулся. Без этих примеров реранкер "
        "проигрывал собственному входу (раздел 7).",
    ])  # fmt: skip
    p(
        f"Всего {num(tr['groups'], 0)} выдач и {num(tr['rows'] / 1e6, 1)} млн строк «кандидат — признаки — сыграл ли». "
        f"Обучение занимает {num(FINAL['train_seconds'], 0)} секунд."
    )
    table([
        ["Группа признаков", "Что в неё входит (простыми словами)"],
        ["Формула", "оценка формулы и место кандидата в ней"],
        ["SASRec", "оценка SASRec и место кандидата у SASRec"],
        ["Похожесть на «интересно»", "насколько игра похожа на понравившиеся — в среднем и на самую похожую, отдельно по историям игроков и по описанию; доля понравившихся с общим жанром"],
        ["Похожесть на «неинтересно»", "то же для непонравившихся — модель учится уводить от них"],
        ["Выбранные жанры", "близость к старту по жанрам; из выбранного ли жанра игра"],
        ["Свойства игры", "популярность, рейтинг, число оценок, возраст игры, есть ли у неё история игроков, доля девушек среди её игроков"],
        ["Ход сессии и повторы", "сколько уже «интересно» и «неинтересно», номер карточки, похожесть на последние показанные, тот же ли разработчик"],
    ], [4.0, 12.5])  # fmt: skip
    importance_chart()
    h2("4.6. Поправка на качество")
    p(
        "Реранкер учится на «сыграл», а нам важно «понравилось». Проверка на 2,3 млн отзывов показала: понравится ли "
        "игра, в основном определяется её качеством, а не вкусом человека. Поэтому к оценке реранкера "
        "прибавляется качество игры — <b>байесовское среднее</b> её оценок:"
    )
    code("качество = (сумма звёзд + 4,0 · 20) / (число оценок + 20)")
    p(
        "Это обычный средний балл, к которому добавлены 20 «виртуальных» оценок по 4,0. У игры с тысячами оценок "
        "они ничего не меняют, а у игры с 10–30 оценками не дают одной-двум пятёркам сделать её «лучшей в каталоге». "
        "Яндекс скрывает рейтинг у игр, где меньше 10 оценок, — для них качество равно 4,0. Вес поправки — 0,5 "
        "(почему — раздел 8)."
    )
    h2("4.7. Разнообразие и подсказка «похожа на …»")
    bullets([
        "До первого «интересно» карточки по очереди берутся из каждого выбранного жанра.",
        "Из оценки вычитается 1,5 · похожесть на пять последних показанных карточек (метод MMR) — чтобы не шли клоны.",
        "Штраф 1,0, если разработчик тот же, что у предыдущей карточки.",
        "Если карточка заметно похожа на одну из понравившихся (сходство векторов от 0,4), сервис может подписать "
        "«похожа на …» — модель объясняет свой выбор.",
    ])  # fmt: skip
    story.append(PageBreak())


# --- 5. метрики ------------------------------------------------------------------------------------------------
def metrics_section():
    h1("5. Как мы проверяем качество")
    p(
        "Все проверки — на 2 000 игроках, которых модель не видела, и на 5 000 авторах отзывов. Каждая проверка "
        "отвечает на свой вопрос:"
    )
    table([
        ["Цифра", "Что значит простыми словами", "Вопрос"],
        ["HR@10", "доля игроков, у которых в первых 10 рекомендациях есть игра, в которую они потом действительно сыграли. Модель видит первые 10 игр истории как «интересно»",
         "угадывает ли модель, во что человек будет играть"],
        ["NDCG@10", "то же, но попадание на первом месте ценится больше, чем на десятом",
         "ставит ли модель лучшее наверх"],
        ["HR@10 в хвосте", "HR@10, если из выдачи и из ответов убрать 200 самых популярных игр",
         "находит ли модель нишевые игры, а не только хиты"],
        ["Сессия: «интересно» из 60", "игрок выбирает два любимых жанра и листает 60 карточек; «интересно» — если игра есть в его истории",
         "насколько быстро модель подстраивается по ответам"],
        ["AUC «понравится»", "по первой половине отзывов автора: ставит ли модель игры, оценённые им потом на 4–5★, выше игр на 1–2★. 0,5 — монетка, 1,0 — всегда",
         "понравится ли игра, а не только «сыграет ли»"],
    ], [3.2, 8.8, 4.5])  # fmt: skip
    box(
        "<b>Почему цифры занижены.</b> «Попадание» засчитывается только если игрок <i>уже играл</i> в эту игру. Но в "
        "истории каждого — лишь 50 последних игр из 19,5 тыс.: игра, которая ему понравилась бы, но которую он "
        "просто не встречал, считается промахом. Поэтому важны не сами проценты, а <b>сравнение</b> с популярным "
        "и с более простыми вариантами на одних и тех же игроках. Живая проверка на людях (демо-стенд) даст "
        "настоящие цифры.",
        "warn",
    )


# --- 6. результаты -----------------------------------------------------------------------------------------------
LABELS = ["популярное", "формула", "формула\n+ SASRec", "итоговая\nмодель"]
METHODS = [POP, FORMULA, FORMULA_SEQ, OURS_M]
COLORS = [BASE, MUTED, SEQ, OURS]


def results_section():
    h1("6. Результаты итоговой модели")
    p(
        "Итоговая модель против трёх более простых вариантов на одних и тех же 2 000 тестовых игроках (сессия — "
        "500 из них, «понравится» — 5 000 авторов отзывов)."
    )
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.0))
    for ax, key, title in zip(axes, ["HR@10", "NDCG@10", "tail"],
                              ["Угадан хоть один (HR@10)", "С учётом места (NDCG@10)", "В хвосте (вне топ-200)"],
                              strict=True):  # fmt: skip
        vals = [m[key] for m in METHODS]
        ax.bar(range(4), vals, color=COLORS)
        ax.set_xticks(range(4), LABELS, fontsize=6.8)
        ax.set_title(title)
        ax.set_ylim(0, max(vals) * 1.2)
        value_labels(ax, range(4), vals, lambda v: num(v, 3))
    figure(
        fig,
        f"Статическая проверка. Итоговая модель угадывает у {pct(OURS_M['HR@10'])} игроков против "
        f"{pct(POP['HR@10'])} у популярного, а нишевые игры — почти в 4 раза чаще.",
    )
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.2), gridspec_kw={"width_ratios": [2, 1]})
    x = np.arange(3)
    for i, (m, lab, c) in enumerate(zip(METHODS, LABELS, COLORS, strict=True)):
        axes[0].bar(x + (i - 1.5) * 0.2, [m["s1"], m["s2"], m["s3"]], 0.2, label=lab.replace("\n", " "), color=c)
    axes[0].set_xticks(x, ["карточки 1–10", "11–30", "31–60"])
    axes[0].set_title("«Интересно» по ходу сессии")
    axes[0].legend(frameon=False, fontsize=7.5, ncol=2)
    vals = [m["AUC"] for m in METHODS]
    axes[1].bar(range(4), vals, color=COLORS)
    axes[1].set_xticks(range(4), LABELS, fontsize=6.3)
    axes[1].set_ylim(0.5, 0.72)
    axes[1].axhline(0.71, color=ACCENT, lw=1, ls="--")
    axes[1].text(3.4, 0.712, "потолок ≈0,71", ha="right", va="bottom", fontsize=7, color=ACCENT)
    axes[1].set_title("Понравится (AUC)")
    value_labels(axes[1], range(4), vals, lambda v: num(v, 3))
    figure(
        fig,
        "Слева: имитация сессии, 500 игроков — выигрыш у популярного растёт с каждым ответом. Справа: игры, "
        "которые модель ставит выше, чаще оценены на 4–5★; потолок на публичных данных — около 0,71 (раздел 8).",
    )
    rows = [["", "Популярность", "Формула", "Формула + SASRec", "Итоговая модель"]]
    spec = [
        ("HR@10", "HR@10", lambda v: num(v, 3)), ("NDCG@10", "NDCG@10", lambda v: num(v, 3)),
        ("HR@10 в хвосте", "tail", lambda v: num(v, 3)), ("Сессия: «интересно» из 60", "session", lambda v: num(v, 2)),
        ("…на первых 10 карточках", "s1", lambda v: num(v, 2)), ("AUC «понравится»", "AUC", lambda v: num(v, 3)),
        ("Почти клон подряд", "clones", lambda v: num(v, 1) + "%"),
        ("Разных игр в топ-10 у всех игроков", "games", lambda v: num(v, 0)),
    ]  # fmt: skip
    for name, key, fmt in spec:
        rows.append([name] + [fmt(m[key]) for m in METHODS])
    table(rows, [4.8, 2.8, 2.5, 3.0, 3.4])
    bullets([
        f"<b>Против популярного:</b> HR@10 +{num(100 * (OURS_M['HR@10'] - POP['HR@10']), 1)} п.п., в хвосте — в "
        f"{num(OURS_M['tail'] / POP['tail'], 1)} раза, в сессии на {pct(OURS_M['session'] / POP['session'] - 1, 0)} "
        f"больше «интересно», «понравится» {num(POP['AUC'], 3)} → {num(OURS_M['AUC'], 3)}.",
        f"<b>Против формулы + SASRec</b> (то, что реранкер получает на вход): HR@10 чуть ниже "
        f"({num(OURS_M['HR@10'], 3)} против {num(FORMULA_SEQ['HR@10'], 3)}), но в сессии на "
        f"{pct(OURS_M['session'] / FORMULA_SEQ['session'] - 1, 0)} больше «интересно», «понравится» "
        f"{num(FORMULA_SEQ['AUC'], 3)} → {num(OURS_M['AUC'], 3)} и почти втрое меньше клонов подряд. Разницу в HR@10 "
        "даёт поправка на качество — сознательный выбор (раздел 8).",
        f"<b>Список популярного</b> показывает всем 2 000 игрокам одни и те же {num(POP['games'], 0)} игр; "
        f"итоговая модель — {num(OURS_M['games'], 0)} разных.",
    ])  # fmt: skip
    story.append(PageBreak())


# --- 7. как выбирали ---------------------------------------------------------------------------------------------
def stages() -> list[tuple[str, str, float, float, float]]:
    """(подпись, задача, static HR@10, «интересно» из 60, AUC) для каждого шага улучшений."""
    g_st = {r["выдача"]: r for r in GENDER["static"] if r["игроки"] == "все"}
    g_se = {r["выдача"]: r for r in GENDER["session"] if r["игроки"] == "все"}
    g_ex = by(GENDER["explicit"])
    r_st, r_se, r_ex = by(RANKER12["static"]), by(RANKER12["session"]), by(RANKER12["explicit"])
    seq = method("персональная: реранкер")
    return [
        ("популярность", "база", POP["HR@10"], POP["session"], POP["AUC"]),
        ("формула", "#6–8", FORMULA["HR@10"], FORMULA["session"], FORMULA["AUC"]),
        ("+ реранкер", "#12", r_st["персональная: реранкер"]["HR@10"], r_se["реранкер + качество 1.0"]["всего из 60"],
         r_ex["реранкер + качество 1.0"]["AUC 4–5★ против 1–2★"]),
        ("+ байесовское\nкачество", "#14", g_st["реранкер без пола"]["HR@10"], g_se["реранкер без пола"]["всего из 60"],
         g_ex["реранкер без пола"]["AUC 4–5★ против 1–2★"]),
        ("+ доля девушек\nу игры", "#16", g_st["реранкер: доля девушек у игры"]["HR@10"],
         g_se["реранкер: доля девушек у игры"]["всего из 60"], g_ex["реранкер: доля девушек у игры"]["AUC 4–5★ против 1–2★"]),
        ("+ SASRec", "#24", seq["HR@10"], seq["session"], seq["AUC"]),
        ("+ вернувшийся\nигрок", "#26", OURS_M["HR@10"], OURS_M["session"], OURS_M["AUC"]),
    ]  # fmt: skip


def evolution_chart():
    st = stages()
    fig, axes = plt.subplots(3, 1, figsize=(10, 6.6), sharex=True)
    x = np.arange(len(st))
    colors_ = [BASE] + [MUTED] * (len(st) - 2) + [OURS]
    for ax, col, title, fmt, lo in (
        (axes[0], 2, "Угадан хоть один (HR@10)", lambda v: num(v, 3), 0.5),
        (axes[1], 3, "«Интересно» из 60 карточек", lambda v: num(v, 2), 4.0),
        (axes[2], 4, "Понравится (AUC)", lambda v: num(v, 3), 0.5),
    ):
        vals = [s[col] for s in st]
        ax.bar(x, vals, color=colors_, width=0.6)
        ax.set_ylim(lo, max(vals) + (max(vals) - lo) * 0.22)
        ax.set_title(title, loc="left")
        value_labels(ax, x, vals, fmt)
    axes[2].set_xticks(x, [f"{s[0]}\n{s[1]}" for s in st], fontsize=7.5)
    figure(
        fig,
        "Как модель становилась лучше: каждый шаг — отдельный прогон на тех же тестовых игроках, номер — задача "
        "в репозитории. Ось начинается не с нуля, чтобы были видны различия; колебания в сотые доли — шум.",
    )


def history_section():
    h1("7. Как мы выбирали модель")
    p(
        "Мы не выбирали «самую модную» модель — мы шли маленькими шагами. Каждое изменение проверялось на одних и "
        "тех же отложенных игроках всеми протоколами сразу и оставалось, только если помогало и ничего важного не "
        "ломало. Всё, что не помогло, записано вместе с цифрами — так же честно, как то, что помогло."
    )
    evolution_chart()
    p(
        "Провал «интересно» на шаге #14 — не ошибка: здесь мы сознательно отдали часть «сыграет» ради «понравится» "
        "(AUC 0,621 → 0,664, раздел 8). Следующие шаги вернули «интересно» почти к прежнему уровню, не теряя "
        "«понравится», а последний поднял угадывание у вернувшихся игроков."
    )
    h2("Что пробовали и что решили")
    table([
        ["Идея", "Что показала проверка", "Решение"],
        ["Векторы только по описанию vs по историям игроков", "истории сильнее описаний, вместе лучше всего", "гибрид — <b>оставили</b>"],
        ["Нейросетевые векторы описаний (e5) вместо TF-IDF (#7)", "на одном тексте хуже: 0,60 против 0,70 — игроки идут за конкретными словами (BMW, обби); в гибриде — равенство", "TF-IDF — проще и без видеокарты"],
        ["Правила разнообразия (#8)", "клонов подряд вчетверо меньше, «интересно» на первых 10 карточках +7%", "<b>оставили</b>"],
        ["Реранкер LightGBM поверх формулы (#12)", "«интересно» +16% к формуле", "<b>оставили</b>"],
        ["Поправка на качество: сырой рейтинг → байесовское среднее (#14)", "«понравится» 0,621 → 0,664", "<b>оставили</b>, вес 0,5"],
        ["Отсев худших 20–30% игр (#14)", "проигрывает плавной поправке", "выключено"],
        ["Отдельная модель «понравится» (#14)", "всего +0,01 к одному качеству игры", "не нужна"],
        ["Векторы вкуса по 2,3 млн оценок (#14)", "AUC 0,527 — как монетка: единицы ставят за рекламу и баги, а не «не мой жанр»", "отказались"],
        ["Пол игрока (#16)", "важность 0,2% — последнее место; без указанного пола даже хуже", "пол <b>не спрашиваем</b>"],
        ["Доля девушек среди игроков игры (#16)", "«интересно» +2%, HR@10 +1,3 п.п.", "<b>оставили</b>"],
        ["SASRec, маленький (#24)", "полнота кандидатов 42,5% → 46,1%, хвост +3,6 п.п.", "<b>оставили</b>"],
        ["SASRec крупнее: 128 чисел, 3 слоя (#24)", "дважды скатился к «популярному»: 5,7–5,9% против 19,8%", "оставили маленький"],
        ["Примеры «вернувшийся игрок» для реранкера (#26)", "HR@10 0,804 → 0,825, «понравится» 0,664 → 0,670", "<b>оставили</b>"],
        ["Больше игроков для реранкера (#26)", "на 2 500 игроках то же качество, что на 5 000", "не нужно"],
    ], [5.3, 7.4, 3.8])  # fmt: skip


# --- 8. компромисс ---------------------------------------------------------------------------------------------
def trade_off_section():
    h1("8. «Сыграет» или «понравится»")
    p(
        "У рекомендаций две цели, и они тянут в разные стороны. <b>«Сыграет»</b> — модель угадывает игры, в которые "
        "человек пойдёт: часто это популярные и залипательные. <b>«Понравится»</b> — игра действительно хорошая: "
        "её оценили на 4–5★. Хорошо оценённые игры — не всегда те, в которые больше всего играют."
    )
    p("Поправка на качество — это ручка между двумя целями. Мы проверили её положения на итоговой модели:")
    pts = [(w, HISTORY[name]) for w, name in (
        (0.0, "сессии + история, без поправки на качество"), (0.15, "сессии + история, поправка 0.15"),
        (0.3, "сессии + история, поправка 0.3"), (0.5, "сессии + история"))]  # fmt: skip
    fig, ax = plt.subplots(figsize=(7.5, 4.0))
    xs = [r["сессия: всего из 60"] for _, r in pts]
    ys = [r["AUC 4–5★ против 1–2★"] for _, r in pts]
    ax.plot(xs, ys, "-o", color=OURS, ms=5, label="итоговая модель, разный вес качества")
    for (w, _), x_, y_ in zip(pts, xs, ys, strict=True):
        ax.annotate(f"вес {num(w, 2).rstrip('0').rstrip(',')}", (x_, y_), xytext=(5, 4), textcoords="offset points",
                    fontsize=7.5, color=OURS)  # fmt: skip
    for m, lab, c in ((POP, "популярность", BASE), (FORMULA, "формула", MUTED), (FORMULA_SEQ, "формула + SASRec", SEQ)):
        ax.scatter([m["session"]], [m["AUC"]], color=c, zorder=3, s=30)
        ax.annotate(lab, (m["session"], m["AUC"]), xytext=(5, -11), textcoords="offset points", fontsize=7.5)
    ax.scatter([xs[-1]], [ys[-1]], s=170, facecolors="none", edgecolors=ACCENT, lw=2, zorder=4)
    ax.axhline(0.71, color=ACCENT, lw=0.8, ls="--")
    ax.text(min(xs + [POP["session"]]), 0.712, "потолок «понравится» на публичных данных ≈0,71", fontsize=7,
            color=ACCENT, va="bottom")  # fmt: skip
    ax.set_xlabel("«интересно» из 60 карточек (сыграет)")
    ax.set_ylabel("AUC: 4–5★ выше 1–2★ (понравится)")
    ax.set_ylim(0.53, 0.73)
    ax.legend(frameon=False, fontsize=7.5, loc="center left")
    ax.set_title("Компромисс «сыграет — понравится»")
    figure(fig, "Чем больше вес качества, тем чаще игра нравится и тем реже это то, во что человек пойдёт сам. "
           "Выбрана точка с весом 0,5 (обведена).")  # fmt: skip
    rows = [["Вес качества", "HR@10", "«Интересно» из 60", "AUC «понравится»"]]
    for w, r in pts:
        rows.append(
            [num(w, 2), num(r["HR@10"], 3), num(r["сессия: всего из 60"], 2), num(r["AUC 4–5★ против 1–2★"], 3)]
        )
    table(rows, [3.0, 3.0, 4.0, 4.0], bold_rows=(4,))
    bullets([
        "<b>Почему 0,5.</b> Трек — про то, чтобы игра <i>понравилась</i>. При весе 0,5 итоговая модель не хуже "
        "предыдущей ни по одному показателю (разница в сессии — в пределах шума) и ближе всех к потолку "
        "«понравится».",
        "<b>Почему потолок 0,71.</b> На публичных данных «понравится» почти целиком — качество самой игры: "
        "даже модель, обученная прямо на оценках, не добавляет к качеству больше 0,01. Личный вкус в отзывах "
        "почти не виден — чтобы его увидеть, скорее всего нужны данные самой платформы (время в игре, возвраты).",
        "<b>Как поменять.</b> Если продукту важнее «сыграет», вес 0,3 даёт +7% «интересно» ценой −0,022 AUC. "
        "Это одна константа <font face='DejaVu-Mono'>QUALITY_WEIGHT</font> в "
        "<font face='DejaVu-Mono'>src/recommender/model.py</font>, переобучать ничего не нужно.",
    ])  # fmt: skip


# --- 9. польза -------------------------------------------------------------------------------------------------
def benefits_section():
    h1("9. Чем модель полезна")
    h2("Игроку")
    bullets([
        f"Находит интересное быстрее: за 60 карточек на {pct(OURS_M['session'] / POP['session'] - 1, 0)} больше "
        f"интересных игр, чем список популярного, уже на первых 10 — на "
        f"{pct(OURS_M['s1'] / POP['s1'] - 1, 0)} больше.",
        "Подстраивается после каждого ответа, а не раз в день: ответ сразу меняет следующую карточку.",
        "Объясняет выбор: «похожа на …» под карточкой.",
        "Не мучает клонами: серии одинаковых игр и игр одного разработчика подряд отсекаются.",
        "Работает и для нового игрока (по выбранным жанрам или с популярного), и для вернувшегося (по истории).",
    ])  # fmt: skip
    h2("Платформе и разработчикам")
    bullets([
        f"Показывает нишевые игры: в хвосте угадывает в {num(OURS_M['tail'] / POP['tail'], 1)} раза чаще популярного, "
        f"а в рекомендациях 2 000 игроков — {num(OURS_M['games'], 0)} разных игр вместо {num(POP['games'], 0)}. "
        "Небольшие игры получают своих игроков, а не тонут под хитами.",
        "Поднимает хорошие игры: поправка на качество продвигает то, что игроки оценили высоко.",
        "Не требует личных данных: ни пола, ни возраста, ни логина — только жанры и ответы в текущей сессии.",
    ])  # fmt: skip
    h2("В эксплуатации")
    sizes = FINAL["artifact_bytes"]
    table([
        ["Что", "Сколько"],
        ["Время на карточку (ноутбук, один поток процессора)",
         f"{num(CARD_MS['p50'], 1)} мс в медиане, {num(CARD_MS['p95'], 1)} мс у 95% запросов "
         f"({CARD_MS['calls']} настоящих карточек)"],
        ["Из них SASRec", f"{num(FINAL['sasrec_ms'], 1)} мс"],
        ["Видеокарта", "не нужна: numpy и LightGBM"],
        ["Размер модели", f"{num(SIZE_MB, 0)} МБ: каталог с описаниями {num(sizes['games.json'] / 1e6, 0)} МБ, векторы "
         f"{num(sizes['vectors.npy'] / 1e6, 0)} МБ, SASRec {num(sizes['sasrec.npz'] / 1e6, 0)} МБ, реранкер "
         f"{num(sizes['ranker.txt'] / 1e6, 0)} МБ"],
        ["Состояние на сервере", "не нужно: ответы сессии присылает клиент, сервер можно перезапускать и размножать"],
        ["Переобучение", "векторы ~10 с, SASRec ~40 мин, обучающие примеры реранкера ~15 мин и само обучение "
         f"{num(FINAL['train_seconds'], 0)} с"],
    ], [6.0, 10.5])  # fmt: skip
    p(
        "Сотня карточек в секунду на одном ядре ноутбука — с запасом для демо, а для нагрузки платформы сервис "
        "без состояния просто размножается."
    )
    story.append(PageBreak())


# --- 10. ограничения -------------------------------------------------------------------------------------------
def limits_section():
    h1("10. Ограничения и что дальше")
    h2("Честно о слабых местах")
    bullets([
        "<b>Офлайн-цифры занижены.</b> «Попадание» — только игра из 50 последних в истории; понравилась бы игра, "
        "которую человек просто не видел, — не знаем.",
        "<b>«Сыграл» ≠ «понравилось».</b> Короткие сессии в истории не отличить от любимых игр: времени в игре в "
        "публичных данных нет.",
        "<b>Реранкер учился на имитации сессии</b> — на других игроках, но того же вида, что и проверка «сессия». "
        "Часть выигрыша там может быть знанием устройства имитации. Статическая проверка и проверка на отзывах "
        "устроены иначе — выигрыш там честный.",
        "<b>Смещение экспозиции.</b> Игроки чаще играют в то, что Яндекс показал на главной, — отсюда сила популярности "
        "в офлайне. В живом сервисе разница с популярным может быть другой.",
        "<b>Активные игроки.</b> Истории собраны через таблицы лидеров — это более активные люди, чем средний игрок.",
        "<b>Потолок отбора.</b> В 300 кандидатов попадает 46% будущих игр игрока: остальные модель не покажет.",
        f"<b>Меньше разных игр.</b> После #26 реранкер чаще сходится на одних и тех же хороших играх: "
        f"{num(OURS_M['games'], 0)} разных игр в выдачах против 1 418 до него.",
    ])  # fmt: skip
    h2("Что дальше")
    bullets([
        "<b>Живой тест на демо-стенде (#31).</b> Сессии случайно делятся на «нашу модель» и «популярное», считаем долю "
        "«интересно» и нажатий «Играть». Это единственная честная цифра «понравилось».",
        "<b>Больше кандидатов.</b> EASE и «похожие игры» самого Яндекса (собраны, ещё не используются) как "
        "дополнительные источники — поднять потолок отбора с 46%.",
        "<b>Отзывы как ответы для обучения.</b> 4–5★ как «понравилось», 1–2★ как «не понравилось» — прямой сигнал "
        "для реранкера.",
        "<b>Данные платформы.</b> На синтетическом мире, откалиброванном по нашим данным, мы показали: с логами самой "
        "платформы (время в игре, возвраты, реклама) адаптивная модель даёт 93% понравившихся игр, а при пороге "
        "уверенности — 95%. Подробно — <font face='DejaVu-Mono'>docs/report.pdf</font> и "
        "<font face='DejaVu-Mono'>docs/synthetic.md</font>. Это не итоговая модель, а ответ на вопрос «что даст "
        "Яндексу собственный датасет».",
    ])  # fmt: skip
    h2("Где подробности")
    bullets([
        "<font face='DejaVu-Mono'>docs/dataset.md</font> — все эксперименты на реальных данных с таблицами.",
        "<font face='DejaVu-Mono'>src/recommender/</font> — код модели; "
        "<font face='DejaVu-Mono'>analysis/</font> — скрипты экспериментов и этого документа.",
        "Сборка модели: <font face='DejaVu-Mono'>python -m recommender sequence</font>, затем "
        "<font face='DejaVu-Mono'>python -m recommender build --ranker --sequence artifacts/sasrec.npz</font>.",
    ])  # fmt: skip
    story.append(PageBreak())


# --- 11. словарь -------------------------------------------------------------------------------------------------
def glossary():
    h1("11. Словарь")
    table([
        ["Термин", "Простыми словами"],
        ["Вектор игры", "набор чисел — «координаты» игры; у похожих игр координаты близки"],
        ["Профиль", "вектор игрока: точка, куда тянут его «интересно» и откуда отталкивают «неинтересно»"],
        ["TF-IDF, LSA", "способ превратить текст описания в числа: важные слова весят больше; LSA сжимает до 256 чисел"],
        ["PureSVD", "раскладывает таблицу «игрок × игра» так, что игры одной аудитории получают близкие векторы"],
        ["SASRec", "маленькая нейросеть-трансформер: по порядку игр угадывает следующую, как подсказка слова на клавиатуре"],
        ["Кандидаты", "300 игр, которые дешёвые шаги отобрали для дорогого реранкера"],
        ["Реранкер", "модель, которая переставляет кандидатов в лучшем порядке"],
        ["LightGBM, бустинг", "сотни маленьких деревьев «если — то», каждое исправляет ошибки предыдущих"],
        ["Признак", "одно число о кандидате, на которое смотрит реранкер: похожесть, популярность, номер карточки…"],
        ["Важность признака", "какая доля качества реранкера приходится на этот признак"],
        ["Байесовское среднее", "средний балл с поправкой на малое число оценок: тянет к 4,0, пока оценок мало"],
        ["MMR", "правило разнообразия: из оценки вычитается похожесть на только что показанное"],
        ["Утечка", "когда модель при обучении видела то, на чём её проверяют, — цифры завышены"],
        ["HR@10, NDCG@10, AUC", "цифры качества — раздел 5"],
        ["Хвост", "все игры, кроме 200 самых популярных"],
        ["п.п.", "процентные пункты: 80% → 82% — это +2 п.п."],
    ], [4.0, 12.5])  # fmt: skip


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("DejaVu", 7.5)
    canvas.setFillColor(colors.HexColor("#8A93A0"))
    canvas.drawString(2 * cm, 1.2 * cm, "Во что сыграть дальше? · итоговая модель")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, str(doc.page))
    canvas.restoreState()


def main() -> None:
    title_page()
    what_it_does()
    one_page()
    data_section()
    how_it_works()
    metrics_section()
    results_section()
    history_section()
    trade_off_section()
    benefits_section()
    limits_section()
    glossary()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                            bottomMargin=1.8 * cm, title="Во что сыграть дальше? Итоговая модель",
                            author="Crows from HSE")  # fmt: skip
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"{OUT}: {fig_no[0]} рисунков")


if __name__ == "__main__":
    main()
