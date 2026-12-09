"""PDF-отчёт (#22): датасет, модель на реальных данных и синтетика — с графиками и простым языком.

Запуск из корня репо (нужны CSV скрапера в data/export/, data/eda.duckdb и результаты прогонов в data/eval/):
    uv run --with matplotlib --with reportlab --with duckdb python analysis/report.py

Все графики строятся из данных и сохранённых результатов прогонов; числа в тексте взяты из тех же файлов
или из docs/dataset.md и docs/synthetic.md.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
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
DATA = ROOT / "data" / "export"
EVAL = ROOT / "data" / "eval"
OUT = ROOT / "docs" / "report.pdf"
FIG = Path(tempfile.mkdtemp(prefix="report-"))

# --- оформление ---------------------------------------------------------------------------------------------
OURS, BASE, MUTED, ACCENT, GOOD = "#2F6FED", "#9AA4B2", "#C9D1DC", "#E8590C", "#2B8A3E"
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
}  # fmt: skip

story: list = []
fig_no = [0]


def num(x: float, digits: int = 1) -> str:
    return f"{x:,.{digits}f}".replace(",", " ").replace(".", ",")


def pct(x: float, digits: int = 1) -> str:
    return num(100 * x, digits) + "%"


def h1(t):
    story.append(Paragraph(t, S["h1"]))


def h2(t):
    story.append(Paragraph(t, S["h2"]))


def p(t):
    story.append(Paragraph(t, S["p"]))


def box(t):
    story.append(Paragraph(t, S["box"]))


def bullets(items):
    for it in items:
        story.append(Paragraph(it, S["li"], bulletText="•"))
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


def table(rows: list[list], widths: list[float], header: bool = True):
    data = [
        [Paragraph(str(c), S["cellb"] if (header and i == 0) else S["cell"]) for c in r] for i, r in enumerate(rows)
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
    t.setStyle(TableStyle(style))
    story.append(t)
    story.append(Spacer(1, 8))


def load(name: str) -> dict:
    return json.loads((EVAL / name).read_text(encoding="utf-8"))


def bar_labels(ax, bars, fmt, inside: bool = False):
    for b in bars:
        v = b.get_width() if b.get_width() != 0 else 0
        ax.text(v, b.get_y() + b.get_height() / 2, " " + fmt(v), va="center", fontsize=7.5)


def hbar(ax, labels, values, colors_, fmt, xlabel=""):
    y = np.arange(len(labels))[::-1]
    bars = ax.barh(y, values, color=colors_, height=0.65)
    ax.set_yticks(y, labels)
    ax.set_xlabel(xlabel)
    ax.grid(axis="y", visible=False)
    bar_labels(ax, bars, fmt)
    ax.set_xlim(0, max(values) * 1.18)
    return bars


# --- данные ---------------------------------------------------------------------------------------------------
con = duckdb.connect(str(ROOT / "data" / "eda.duckdb"), read_only=True)
q = lambda sql: con.execute(sql).df()  # noqa: E731
CAT = "in_catalog = 1"
n_games = q(f"select count(*) n from games where {CAT}").n[0]


def title_page():
    story.append(Spacer(1, 3 * cm))
    story.append(Paragraph("Во что сыграть дальше?", S["title"]))
    story.append(Paragraph("Датасет, модель рекомендаций и синтетические данные платформы", S["subtitle"]))
    story.append(Spacer(1, 0.4 * cm))
    story.append(Paragraph("Команда Crows from HSE · трек 3 «Вовлечение и возвращение» · декабрь 2026", S["subtitle"]))
    story.append(Spacer(1, 1.2 * cm))
    box(
        "<b>Коротко.</b> Мы собрали публичные данные Яндекс Игр: 20 тыс. игр, 119 тыс. игроков с историями, "
        "2,3 млн отзывов. На них построили модель, которая показывает по одной игре и подстраивается под "
        "каждый ответ игрока: на отложенных игроках она угадывает в 80% случаев против 58% у популярного, "
        "а в имитации сессии находит на 48% больше интересных игр. Затем на синтетическом мире, "
        "откалиброванном по реальным данным, показали, что даст платформе её собственный датасет: "
        "<b>93% понравившихся</b> у адаптивной модели и <b>95%</b> при пороге уверенности, при 0,1 мс на карточку."
    )
    p("<b>Что внутри</b>")
    bullets([
        "1. Откуда данные.",
        "2. Таблицы и поля датасета — каждое поле простым языком.",
        "3. Что показывают данные — распределения, перекосы, сюрпризы.",
        "4. Как работает модель на реальных данных — от векторов игр до реранкера и разнообразия.",
        "5. Как мы проверяем качество — три протокола и их результаты.",
        "6. Синтетический мир платформы — зачем он, как устроен и откалиброван.",
        "7. Адаптивная модель на данных платформы — профиль игрока и обновление после каждого ответа.",
        "8. Результаты на синтетике — что даёт каждый вид данных и где выходит 95%.",
        "9. Выводы и ограничения.",
    ])  # fmt: skip
    story.append(PageBreak())


# --- 1. источники и поля --------------------------------------------------------------------------------------
def sources():
    h1("1. Откуда данные")
    p(
        "Данные собрал наш скрапер (<font face='DejaVu-Mono'>scraper/</font>) через те же публичные JSON-адреса, "
        "которыми пользуется сам сайт Яндекс Игр: обычные HTTP-запросы без авторизации, cookies и браузера. "
        "Результат — база SQLite и выгрузка в CSV (2,2 ГБ). Имена, аватары и числовые идентификаторы людей не "
        "сохраняются: для рекомендаций они не нужны."
    )
    table([
        ["Источник", "Что даёт"],
        ["Каталог «Все игры»", "все ~20 тыс. игр, их жанры, теги и позицию в каталоге"],
        ["Карточка игры (до 100 игр за запрос)", "описание, инструкцию, распределение оценок 1–5, языки, наличие таблиц лидеров и покупок"],
        ["Похожие игры", "30 рекомендаций самого Яндекса к каждой игре"],
        ["Таблицы лидеров", "топ-20 каждой таблицы — так мы находим ники активных игроков"],
        ["Игровой профиль игрока", "уровень, дата регистрации, время в играх, 50 последних сыгранных игр, его оценки"],
        ["Отзывы на игру (Яндекс Отзывы)", "публичные отзывы с оценкой 1–5 и анонимным id автора"],
        ["Профиль автора отзывов", "счётчики его отзывов по разделам Яндекс Отзывов"],
        ["Пол игрока (#16)", "выводится из имени в профиле словарём русских имён; на диск пишется только m / f, имя не сохраняется"],
    ], [5.2, 11.3])  # fmt: skip
    story.append(PageBreak())


def fields():
    h1("2. Таблицы и поля датасета")
    p(
        "Ниже — каждая таблица выгрузки и каждое её поле. Ключ игры везде — <b>app_id</b>, ссылка на запуск — "
        "<font face='DejaVu-Mono'>yandex.ru/games/app/&lt;app_id&gt;</font>. Пользователи живут в двух "
        "независимых пространствах: <b>игроки</b> (ник в Яндекс Играх) и <b>авторы отзывов</b> (анонимный id в "
        "Яндекс Отзывах); связать их по API нельзя."
    )
    counts = {
        t: q(f"select count(*) n from {t}").n[0]
        for t in ["games", "categories", "game_categories", "tags", "game_tags", "player_games", "players",
                  "player_reviews", "ugc_reviews", "ugc_authors", "similar_games", "leaderboards",
                  "leaderboard_entries", "interactions"]
    }  # fmt: skip
    with open(DATA / "player_gender.csv", encoding="utf-8") as f:
        counts["player_gender"] = sum(1 for _ in f) - 1
    w = [3.6, 12.9]

    def t(name, purpose, rows):
        h2(f"{name} — {num(counts[name], 0)} строк")
        p(purpose)
        table([["Поле", "Что значит"], *rows], w)

    t("games", "Карточки игр — главный справочник: всё, что показываем на карточке, и признаки качества.", [
        ["app_id", "номер игры в Яндекс Играх"], ["slug", "часть адреса страницы игры"],
        ["title", "название"], ["developer_id, developer_name", "разработчик: номер и название студии"],
        ["rating", "средняя оценка игры на сайте; 0 — если оценок меньше 10: тогда Яндекс её не показывает"],
        ["rating_count", "сколько оценок поставили; 0 — если меньше 10 (Яндекс скрывает), значений 1–9 не бывает"], ["gq_rating", "внутренний показатель качества Яндекса (часто пуст)"],
        ["age_rating", "возрастная маркировка: 0+, 6+, 12+, 16+, 18+"],
        ["cover_url, icon_url", "обложка и иконка — картинка для карточки"],
        ["play_url", "ссылка «Играть» — кнопка запуска"], ["game_url", "прямой адрес игрового движка"],
        ["description", "описание игры — главный текст для вкусовых векторов"],
        ["instruction", "как играть (управление, правила)"], ["seo_description", "служебный текст для поисковиков"],
        ["score_1 … score_5", "сколько раз игре поставили 1, 2, 3, 4, 5 звёзд — из этого считаем качество (тоже нули, пока оценок меньше 10)"],
        ["first_published", "дата публикации — признак новизны"], ["languages", "языки игры"],
        ["has_leaderboards", "есть ли таблицы лидеров"], ["has_purchases", "есть ли покупки внутри игры"],
        ["in_catalog", "1 — игра в каталоге; 0 — встретилась только в профилях игроков или в «похожих»"],
        ["catalog_rank", "место в разделе «Все игры»"], ["details_status", "удалось ли скачать карточку"],
        ["*_fetched_at", "когда скрапер собрал отзывы, лидерборды, похожие (служебное)"],
    ])  # fmt: skip
    t("categories", "Справочник жанров каталога.", [
        ["category_id", "номер жанра"], ["name", "служебное имя (race, puzzles…)"], ["title", "название для людей («Гоночные игры»)"],
    ])  # fmt: skip
    t("game_categories", "Какие жанры у какой игры (у большинства — два).", [["app_id, category_id", "игра и её жанр"]])
    t("tags", "Справочник тегов — более мелких меток, чем жанры.", [
        ["tag_id", "номер тега"], ["title, slug", "название и служебное имя"], ["games_count", "у скольких игр этот тег"],
    ])  # fmt: skip
    t("game_tags", "Какие теги у какой игры (в среднем 18 на игру).", [["app_id, tag_id", "игра и её тег"]])
    t("player_games", "Истории игроков — главный сигнал вкуса: кто во что играл.", [
        ["nickname", "ник игрока"], ["app_id", "игра"], ["last_played_at", "когда играл последний раз (хранится 50 последних игр)"],
    ])  # fmt: skip
    t("players", "Игровые профили игроков, найденных через таблицы лидеров.", [
        ["nickname", "ник"], ["title, gamer_level", "звание и уровень игрока («Геймер 12 уровня»)"],
        ["status_text", "статус, который игрок написал сам"], ["has_custom_avatar", "поставил ли свой аватар"],
        ["background_id, frame_id", "оформление профиля"], ["registered_at", "дата регистрации (бывает приблизительной — registered_at_approx)"],
        ["days_on_platform", "сколько дней на платформе"], ["games_played_count", "сколько игр сыграл всего"],
        ["total_play_time_minutes", "сколько минут провёл в играх"], ["play_streak_days", "сколько дней подряд играет"],
        ["status, fetched_at", "удалось ли скачать профиль и когда"],
    ])  # fmt: skip
    t("player_reviews", "Оценки игроков с игровым профилем.", [
        ["nickname, app_id", "кто и какую игру оценил"], ["score", "оценка 1–5"], ["text, lang", "текст и язык отзыва"],
        ["created_at, changed_at", "когда написан и изменён"],
    ])  # fmt: skip
    t("ugc_reviews", "Отзывы из Яндекс Отзывов — единственный источник явного «не понравилось» (1–2★).", [
        ["review_id", "номер отзыва"], ["app_id", "игра"], ["author_id", "анонимный id автора (пусто у анонимных)"],
        ["rating", "оценка 1–5"], ["text, lang", "текст и язык"], ["created_at", "дата"], ["likes, dislikes", "реакции других людей на отзыв"],
    ])  # fmt: skip
    t("ugc_authors", "Авторы отзывов.", [
        ["author_id", "анонимный id"], ["gamer_level", "уровень в игровом разделе Отзывов"],
        ["reviews_count, game_reviews_total", "сколько отзывов всего и на игры"],
        ["profile_raw", "сырой ответ профиля: счётчики отзывов по разделам (фильмы, организации…) и «звания»"],
        ["status, fetched_at", "служебное"],
    ])  # fmt: skip
    t("similar_games", "«Похожие игры» самого Яндекса — внешний ориентир.", [
        ["app_id", "игра"], ["similar_app_id", "похожая на неё"], ["position", "место в списке из 30"],
    ])  # fmt: skip
    t(
        "leaderboards",
        "Таблицы лидеров игр.",
        [["app_id, name, title", "игра, служебное имя и название таблицы"], ["fetched_at", "служебное"]],
    )
    t("leaderboard_entries", "Топ-20 каждой таблицы лидеров.", [
        ["app_id, board_name", "таблица"], ["nickname", "игрок"], ["rank, score", "место и счёт"],
    ])  # fmt: skip
    t("interactions", "Единая таблица «пользователь — игра» для удобства анализа (собрана из таблиц выше).", [
        ["user_key", "p:ник — игрок, u:id — автор отзывов"], ["app_id", "игра"],
        ["kind", "played — играл, rating — оценил (value 1–5), leaderboard — в таблице лидеров (value — лучшее место)"],
        ["value, ts", "значение и время"],
    ])  # fmt: skip
    t("player_gender", "Пол игрока (#16), выведен из имени в профиле; имена не сохраняются.", [
        ["nickname", "ник"], ["gender", "m — мужской, f — женский, пусто — не удалось определить (латиница, ник вместо имени)"],
    ])  # fmt: skip
    story.append(PageBreak())


# --- 2. что в данных -----------------------------------------------------------------------------------------
def data_charts():
    h1("3. Что показывают данные")
    p(
        f"В каталоге {num(n_games, 0)} игр. У всех есть описание, обложка и ссылка запуска — для карточки "
        "ничего дозаполнять не нужно. Дальше — главные особенности данных, которые определили устройство модели."
    )

    g = q(f"""select c.title, count(*) n from game_categories gc join categories c using (category_id)
              join games g using (app_id) where g.{CAT} group by 1 order by n desc""")
    fig, ax = plt.subplots(figsize=(7.5, 5.6))
    cols = [ACCENT if t == "Казуальные" else OURS for t in g.title]
    hbar(ax, list(g.title), list(g.n), cols, lambda v: num(v, 0), "игр")
    ax.set_title("Жанры каталога: «Казуальные» — у половины игр")
    figure(
        fig,
        "Число игр по жанрам. Жанров всего 29, у 80% игр ровно два. «Казуальные» почти ничего не говорят "
        "о вкусе, поэтому различать игры приходится по описаниям и тегам, а жанры годятся для первого экрана.",
    )

    tg = q("select title, games_count from tags order by games_count desc limit 20")
    noisy = tg.games_count > n_games / 3
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    hbar(ax, list(tg.title), list(tg.games_count), [MUTED if x else OURS for x in noisy], lambda v: num(v, 0), "игр")
    ax.set_title("Самые частые теги: сверху — SEO-шум")
    figure(
        fig,
        "20 самых частых тегов. Серые стоят больше чем у трети каталога («бесплатные», «без скачивания») — "
        "это метки для поисковиков, а не про игру; модель их выбрасывает. Синие — полезные признаки.",
    )

    d = q(f"select length(description) n from games where {CAT} and description is not null").n
    r = q(f"select rating_count from games where {CAT}").rating_count
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    axes[0].hist(d.clip(upper=1500), bins=50, color=OURS)
    axes[0].axvline(d.median(), color=ACCENT, lw=1.5)
    axes[0].set_title(f"Длина описания, медиана {num(d.median(), 0)} символов")
    axes[0].set_xlabel("символов")
    hidden = int((r == 0).sum())
    assert not ((r > 0) & (r < 10)).any(), "ожидали: меньше 10 оценок Яндекс не показывает"
    shown = np.log10(r[r >= 10])
    bins = np.linspace(1, shown.max(), 41)
    axes[1].hist(shown, bins=bins, color=OURS, label="рейтинг показан (≥ 10 оценок)")
    axes[1].bar(0.35, hidden, width=0.5, color=ACCENT, label="меньше 10 оценок — скрыто")
    axes[1].text(0.35, hidden, num(hidden, 0), ha="center", va="bottom", fontsize=7.5)
    axes[1].axvline(1, color="#5C6470", ls="--", lw=1)
    axes[1].set_title("Число оценок у игры (логарифм)")
    axes[1].set_xticks([0.35, 1, 2, 3, 4, 5], ["< 10", "10", "100", "1 тыс.", "10 тыс.", "100 тыс."])
    axes[1].legend(frameon=False, fontsize=7)
    figure(
        fig,
        "Слева: описания короткие — обычно 300–760 символов; пик у 1000 — похоже, сайт ограничивает "
        "длину описания (длиннее 1 019 символов нет ни одного). Справа: Яндекс показывает рейтинг и число оценок "
        f"только с 10 оценок — у {pct(hidden / len(r), 0)} игр их меньше, и в данных там стоят нули "
        "(оранжевый столбик); игр с 1–9 оценками в данных нет совсем. Дальше — от 10 до "
        f"{num(r.max() / 1000, 0)} тыс. оценок. Средний рейтинг у игр с 10–30 оценками шумный, а у скрытых — 0, "
        "поэтому качество считаем байесовским средним (раздел 4.4).",
    )

    sc = q(
        f"select sum(score_1) s1, sum(score_2) s2, sum(score_3) s3, sum(score_4) s4, sum(score_5) s5 from games where {CAT}"
    )
    rv = q("select rating, count(*) n from ugc_reviews group by 1 order by 1")
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    v = sc.iloc[0].to_numpy(float)
    axes[0].bar(range(1, 6), v / v.sum(), color=[ACCENT, ACCENT, MUTED, OURS, OURS])
    axes[0].set_title("Все оценки игр на сайте")
    axes[1].bar(rv.rating, rv.n / rv.n.sum(), color=[ACCENT, ACCENT, MUTED, OURS, OURS])
    axes[1].set_title(f"Отзывы с текстом ({num(rv.n.sum() / 1e6, 1)} млн)")
    for ax in axes:
        ax.set_xlabel("звёзд")
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    figure(
        fig,
        "Оценки сильно скошены к пятёркам: люди оценивают в основном то, что им понравилось. Но единицы — "
        "около 16% — единственный явный сигнал «не понравилось» в данных.",
    )

    pl = q("select app_id, count(*) n from player_games group by 1 order by n desc").n.to_numpy(float)
    share_items = np.arange(1, len(pl) + 1) / len(pl)
    share_plays = np.cumsum(pl) / pl.sum()
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    ax.plot(share_items, share_plays, color=OURS, lw=2)
    ax.plot([0, 1], [0, 1], color=MUTED, ls="--", lw=1)
    k50 = np.searchsorted(share_plays, 0.5)
    ax.scatter([share_items[k50]], [0.5], color=ACCENT, zorder=3)
    ax.annotate(
        f"{pct(share_items[k50], 0)} игр дают половину всех запусков",
        (share_items[k50], 0.5),
        xytext=(0.18, 0.35),
        fontsize=8,
        arrowprops=dict(arrowstyle="->", color=ACCENT),
    )
    ax.set_xlabel("доля игр (от популярных к редким)")
    ax.set_ylabel("доля всех сыгрываний")
    ax.set_title("Популярность сосредоточена в голове каталога")
    figure(
        fig,
        "Кривая концентрации: немногие игры собирают большую часть игроков. Поэтому выдача «по популярности» — "
        "сильный соперник, а ценность персонализации — в длинном хвосте, где популярность бессильна.",
        12,
    )

    hl = q("select nickname, count(*) k from player_games group by 1").k
    gp = q("select games_played_count from players where status = 'ok' and games_played_count > 0").games_played_count
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    axes[0].hist(hl, bins=50, color=OURS)
    axes[0].set_title(f"Длина истории: медиана {num(hl.median(), 0)} игр")
    axes[0].set_xlabel("игр в истории (не больше 50)")
    axes[1].hist(np.log10(gp), bins=50, color=OURS)
    axes[1].set_title(f"Всего сыграно игр: медиана {num(gp.median(), 0)}")
    axes[1].set_xticks([0, 1, 2, 3, 4], ["1", "10", "100", "1 тыс.", "10 тыс."])
    figure(
        fig,
        f"Слева: у {num(len(hl) / 1000, 0)} тыс. игроков хранится до 50 последних игр — это 4,4 млн пар "
        "«игрок — игра», покрыто 95% каталога. Справа: игроки найдены через таблицы лидеров, поэтому выборка "
        "смещена к активным — у типичного больше сотни игр.",
    )

    yr = q(f"select year(first_published) y, count(*) n from games where {CAT} group by 1 order by 1")
    ag = q(f"select age_rating a, count(*) n from games where {CAT} group by 1 order by n desc")
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    axes[0].bar(yr.y.astype(int), yr.n, color=OURS)
    axes[0].set_title("Игр опубликовано по годам")
    axes[1].bar(ag.a, ag.n, color=[ACCENT if a == "18+" else OURS for a in ag.a])
    axes[1].set_title("Возрастная маркировка")
    figure(
        fig,
        "Слева: треть каталога вышла в 2026 году — у новинок ещё нет истории игроков, их выручает "
        "контентная часть модели. Справа: игры 18+ (оранжевые) в историях игроков не встречаются вовсе — "
        "без входа в аккаунт их не видно; в выдачу их не берём.",
    )

    sim = q("select similar_app_id, count(*) n from similar_games group by 1").n.to_numpy()
    never = n_games - len(sim)
    gd = pd.read_csv(DATA / "player_gender.csv", dtype=str).gender.fillna("")
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    axes[0].hist(np.log10(sim), bins=40, color=OURS)
    axes[0].set_xticks([0, 1, 2, 3, 4], ["1", "10", "100", "1 тыс.", "10 тыс."])
    axes[0].set_title(f"«Похожие игры» Яндекса: {pct(never / n_games, 0)} игр — никогда")
    axes[0].set_xlabel("в скольких списках «похожих» стоит игра")
    vals = [(gd == "m").sum(), (gd == "f").sum(), (gd == "").sum()]
    axes[1].pie(
        vals,
        labels=["юноши", "девушки", "не определён"],
        colors=[OURS, ACCENT, MUTED],
        autopct=lambda v: num(v, 0) + "%",
        textprops={"fontsize": 8},
    )
    axes[1].set_title("Пол игроков (по имени в профиле)")
    figure(
        fig,
        "Слева: «похожие» Яндекса указывают на ограниченный круг популярных игр — одна игра стоит в тысячах "
        "списков, а большинство каталога не рекомендуется никогда. Справа: пол удалось определить у 56% "
        "игроков, юношей и девушек почти поровну.",
    )
    story.append(PageBreak())


# --- 3. модель ------------------------------------------------------------------------------------------------
def pipeline_diagram():
    fig, ax = plt.subplots(figsize=(10, 3.4))
    ax.axis("off")
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 3.4)
    steps = [
        (0.1, "Данные", "описания, жанры,\nтеги, истории\nигроков, оценки"),
        (2.1, "Векторы игр", "текст → TF-IDF + LSA\n(256 чисел)\nистории → SVD (128)"),
        (4.1, "Формула", "сходство с профилем\n+ популярность →\n300 кандидатов"),
        (6.1, "Реранкер", "LightGBM,\n24 признака\n+ качество игры"),
        (8.1, "Карточка", "разнообразие:\nне клон, не тот же\nразработчик подряд"),
    ]  # fmt: skip
    for x, head, body in steps:
        ax.add_patch(FancyBboxPatch((x, 0.5), 1.75, 2.4, boxstyle="round,pad=0.05", fc="#EEF3FF", ec=OURS, lw=1.2))
        ax.text(x + 0.875, 2.55, head, ha="center", fontsize=10, fontweight="bold")
        ax.text(x + 0.875, 1.55, body, ha="center", va="center", fontsize=8)
    for x in (1.9, 3.9, 5.9, 7.9):
        ax.add_patch(FancyArrowPatch((x, 1.7), (x + 0.2, 1.7), arrowstyle="-|>", mutation_scale=12, color=OURS))
    ax.annotate(
        "",
        xy=(4.95, 0.45),
        xytext=(8.95, 0.45),
        arrowprops=dict(arrowstyle="-|>", color=ACCENT, connectionstyle="arc3,rad=0.35"),
    )
    ax.text(6.95, 0.05, "ответ «интересно / неинтересно» обновляет профиль", ha="center", color=ACCENT, fontsize=8)
    figure(
        fig,
        "Как устроена выдача: векторы игр считаются заранее, а в сессии работают только формула, "
        "реранкер и правила разнообразия — это доли миллисекунды на карточку.",
    )


def model_section():
    h1("4. Как работает модель на реальных данных")
    p(
        "Модель показывает по одной игре и после каждого ответа подбирает следующую. Внутри — три слоя: "
        "<b>векторы игр</b> (что на что похоже), <b>профиль игрока</b> (что ему нравится) и <b>ранжирование</b> "
        "(какую игру показать сейчас)."
    )
    pipeline_diagram()
    h2("4.1. Векторы игр: «координаты вкуса»")
    p(
        "Каждая игра превращается в набор из 384 чисел. Похожие игры получают близкие наборы. Числа складываются "
        "из двух частей."
    )
    bullets([
        "<b>По описанию, жанрам и тегам (256 чисел).</b> Считаем, какие слова важны для игры (TF-IDF — слово "
        "весит больше, если оно частое в этом описании и редкое в остальных), добавляем жанры и полезные теги, "
        "и сжимаем всё методом LSA до 256 чисел. Эта часть работает и для новых игр, в которые ещё никто не играл.",
        "<b>По историям игроков (128 чисел).</b> Таблица «игрок × игра» из 4,4 млн отметок раскладывается на "
        "множители (SVD): игры, в которые играют одни и те же люди, получают близкие числа. Это главный сигнал — "
        "на наших данных он сильнее описаний.",
        "Мы проверили и нейросетевые векторы описаний (multilingual-e5): в итоговой модели они не дали выигрыша, "
        "а на одном тексте проиграли TF-IDF — игроки идут за конкретными словами вроде «BMW», «обби», «спрунки».",
    ])  # fmt: skip
    h2("4.2. Профиль игрока и формула")
    p("Профиль — точка в тех же координатах. «Интересно» тянет её к игре, «неинтересно» отталкивает:")
    code(
        "профиль = старт по выбранным жанрам + среднее «интересно» − среднее «неинтересно»\n"
        "оценка игры = сходство с профилем + 1,0 · log-популярность"
    )
    p(
        "Старт по жанрам — среднее 50 самых популярных игр выбранных жанров; если жанры пропущены — профиль "
        "пустой и выдача начинается с популярного. Формула быстро отбирает 300 лучших кандидатов из 20 тыс. игр."
    )
    h2("4.3. Реранкер: обученная модель на шаге выбора")
    p(
        "300 кандидатов переупорядочивает градиентный бустинг LightGBM (режим ранжирования). Он учится на "
        "имитации сессий 5 000 отдельных игроков, которых нет ни в обучении векторов, ни в тесте: метка — "
        "сыграл ли человек в игру потом. Признаки кандидата:"
    )
    table([
        ["Группа", "Признаки (простыми словами)"],
        ["Формула", "оценка формулы и место кандидата в ней"],
        ["Сходство по историям", "насколько игра похожа на «интересно» и на «неинтересно» — в среднем и на самую похожую"],
        ["Сходство по описанию", "то же, но по описанию, жанрам и тегам"],
        ["Жанры", "близость к старту по выбранным жанрам; из выбранного ли жанра игра; доля «интересно» с общим жанром"],
        ["Игра", "популярность, рейтинг, число оценок, возраст игры, есть ли у неё история игроков, доля девушек среди её игроков"],
        ["Сессия", "сколько уже ответов «интересно» и «неинтересно», сколько карточек показано"],
        ["Повторы", "сходство с последними показанными, тот же ли разработчик, что у прошлой карточки"],
    ], [3.6, 12.9])  # fmt: skip
    imp = pd.DataFrame(load("gender.json")["importance"]).head(15)
    names = {
        "formula_rank": "место в формуле", "pop": "популярность", "cf_like_mean": "похожесть на «интересно» (истории)",
        "cf_like_max": "макс. похожесть на «интересно» (истории)", "seed_sim": "близость к выбранным жанрам",
        "item_female_share": "доля девушек среди игроков", "formula": "оценка формулы",
        "gender_fit": "игра «своего» пола", "ct_like_mean": "похожесть на «интересно» (описание)",
        "ct_like_max": "макс. похожесть на «интересно» (описание)", "in_genres": "из выбранного жанра",
        "n_liked": "сколько «интересно»", "cf_dis_mean": "похожесть на «неинтересно» (истории)",
        "age_days": "возраст игры", "log_rating_count": "число оценок", "ct_dis_max": "макс. похожесть на «неинтересно» (описание)",
        "ct_dis_mean": "похожесть на «неинтересно» (описание)", "cf_dis_max": "макс. похожесть на «неинтересно» (истории)",
    }  # fmt: skip
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    hbar(ax, [names.get(f, f) for f in imp["признак"]], list(imp["доля важности"]), OURS, lambda v: pct(v, 1))
    ax.set_title("На что смотрит реранкер (15 главных признаков)")
    figure(
        fig,
        "Важность признаков реранкера — доля вклада в качество. Модель опирается на формулу и популярность "
        "и уточняет их похожестью на лайки, жанрами и свойствами игры. Обучен вариант с полом игрока (#16): "
        "«игра своего пола» в итоговой модели убрана — пол самого игрока на последнем месте (0,2%), а доля "
        "девушек среди игроков игры осталась.",
    )
    h2("4.4. Качество игры и «понравится»")
    p(
        "Реранкер учится на «сыграл», а нам важно ещё и «понравилось». Проверка на 2,3 млн отзывов показала: "
        "наши векторы почти не угадывают, понравится ли игра человеку (как монетка), а качество самой игры "
        "угадывает в 70% случаев. Поэтому к оценке реранкера прибавляется <b>качество</b> — байесовское "
        "среднее оценок: у игры с 10–30 оценками оно не верит крайностям и тянется к общему среднему 4,0, "
        "а у игры со скрытым рейтингом (меньше 10 оценок, в данных — 0) равно этому среднему."
    )
    code("качество = (сумма звёзд + 4,0 · 20) / (число оценок + 20)")
    trade_off_chart()
    h2("4.5. Разнообразие первых карточек")
    p(
        "Без правил после одного «интересно» выдача шла сериями клонов — пять дрифтов на BMW подряд. Поэтому: "
        "до первого «интересно» карточки чередуют выбранные жанры; из оценки вычитается похожесть на пять последних "
        "показанных (MMR); тот же разработчик подряд штрафуется."
    )
    fc = pd.DataFrame(load("first-cards-final.json")["session"]).set_index("выдача")
    fc = fc.loc[["базовая: популярность", "как в master: без разнообразия", "персональная"]]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.0))
    labels = ["популярность", "без\nразнообразия", "с\nразнообразием"]
    axes[0].bar(labels, fc["карточки 1–10"].to_numpy(), color=[BASE, MUTED, OURS])
    axes[0].set_title("«Интересно» на первых 10 карточках")
    axes[1].bar(labels, fc["почти клон подряд, %"].to_numpy(), color=[BASE, ACCENT, OURS])
    axes[1].set_title("Почти клон подряд, % карточек")
    for ax, col in zip(axes, ["карточки 1–10", "почти клон подряд, %"], strict=True):
        for i, v in enumerate(fc[col].to_numpy()):
            ax.text(i, v, num(v, 2), ha="center", va="bottom", fontsize=8)
    figure(
        fig,
        "Разнообразие поднимает долю интересных игр на первых карточках и вчетверо сокращает серии клонов "
        "(2 000 игроков).",
    )
    story.append(PageBreak())


def trade_off_chart():
    rf = load("ranker-final.json")
    bq, qf = load("bayes-quality.json"), load("quality-floor.json")

    def pt(d, name):
        s = {r["выдача"]: r["всего из 60"] for r in d["session"]}
        e = {r["выдача"]: r["AUC 4–5★ против 1–2★"] for r in d["explicit"]}
        return s[name], e[name]

    raw = [pt(rf, "персональная: реранкер")] + [pt(rf, f"реранкер + качество {w}") for w in ("0.5", "1.0", "2.0")]
    bayes = [pt(bq, "реранкер без качества"), pt(qf, "байес 0.25"), pt(bq, "реранкер + байес 0.5"),
             pt(bq, "персональная: реранкер"), pt(bq, "реранкер + байес 1.5"), pt(bq, "реранкер + байес 2.0")]  # fmt: skip
    fig, ax = plt.subplots(figsize=(7.5, 4.0))
    for pts, color, label, ws in ((raw, BASE, "сырой рейтинг", ["0", "0,5", "1", "2"]),
                                  (bayes, OURS, "байесовское среднее", ["0", "0,25", "0,5", "1", "1,5", "2"])):  # fmt: skip
        xs, ys = zip(*pts, strict=True)
        ax.plot(xs, ys, "-o", color=color, label=label, ms=4)
        for x, y, w in zip(xs, ys, ws, strict=True):
            ax.annotate(w, (x, y), xytext=(4, 3), textcoords="offset points", fontsize=7, color=color)
    fx, fy = pt(rf, "персональная: формула")
    px, py = pt(rf, "базовая: популярность")
    ax.scatter([fx, px], [fy, py], color=[MUTED, "#5C6470"], zorder=3)
    ax.annotate("формула", (fx, fy), xytext=(5, -10), textcoords="offset points", fontsize=8)
    ax.annotate("популярность", (px, py), xytext=(5, -10), textcoords="offset points", fontsize=8)
    ax.scatter(*pt(bq, "реранкер + байес 0.5"), s=140, facecolors="none", edgecolors=ACCENT, lw=2, zorder=4)
    ax.set_xlabel("«интересно» из 60 карточек (сыграет)")
    ax.set_ylabel("AUC: 4–5★ выше 1–2★ (понравится)")
    ax.set_title("Компромисс «сыграет — понравится»; цифры у точек — вес качества")
    ax.legend(frameon=False, fontsize=8)
    figure(
        fig,
        "Чем больше вес качества, тем чаще игра нравится, но тем реже это то, во что человек сыграет. "
        "Байесовское среднее даёт лучшую кривую, чем сырой рейтинг. Выбрана точка с весом 0,5 (обведена).",
    )


# --- 4. проверка ---------------------------------------------------------------------------------------------
def evaluation_section():
    h1("5. Как мы проверяем качество")
    p("Модель проверяется на игроках, которых она не видела при обучении, тремя способами:")
    bullets([
        "<b>Статическая проверка.</b> Первые 10 игр из истории игрока считаем отмеченными «интересно» и смотрим, "
        "попадут ли в топ-10 выдачи игры, в которые он сыграл потом. HR@10 — доля игроков, у которых угадана хотя бы "
        "одна; NDCG@10 — то же с учётом места в списке.",
        "<b>Имитация сессии.</b> Игрок выбирает два любимых жанра, затем видит 60 карточек по одной. «Интересно» — если "
        "игра есть в его истории. Оценка пессимистичная: несыгранная игра не обязательно неинтересна — он мог её не видеть.",
        "<b>Проверка на оценках.</b> 5 000 авторов отзывов: по первой половине их отзывов ставит ли модель игры, оценённые "
        "потом на 4–5★, выше игр на 1–2★ (AUC; 0,5 — монетка).",
    ])  # fmt: skip
    g = load("gender.json")
    st = {r["выдача"]: r for r in g["static"] if r["игроки"] == "все"}
    se = {r["выдача"]: r for r in g["session"] if r["игроки"] == "все"}
    ex = {r["выдача"]: r for r in g["explicit"]}
    keys = ["базовая: популярность", "формула", "реранкер: доля девушек у игры"]
    labels = ["популярность", "формула", "реранкер"]
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.0))
    for ax, col, title in zip(axes, ["HR@10", "NDCG@10", "HR@10 в хвосте"],
                              ["Угадан хоть один (HR@10)", "С учётом места (NDCG@10)", "В хвосте (вне топ-200)"], strict=True):  # fmt: skip
        vals = [st[k][col] for k in keys]
        ax.bar(labels, vals, color=[BASE, MUTED, OURS])
        ax.set_title(title)
        for i, v in enumerate(vals):
            ax.text(i, v, num(v, 3), ha="center", va="bottom", fontsize=8)
        ax.set_ylim(0, max(vals) * 1.2)
        ax.tick_params(axis="x", labelrotation=15)
    figure(
        fig,
        "Статическая проверка, 2 000 игроков. Персонально угадываем у 80% против 58% у популярного; "
        "в длинном хвосте — почти вчетверо чаще.",
    )
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.2), gridspec_kw={"width_ratios": [2, 1]})
    phases = ["карточки 1–10", "карточки 11–30", "карточки 31–60"]
    x = np.arange(3)
    for i, (k, lab, c) in enumerate(zip(keys, labels, [BASE, MUTED, OURS], strict=True)):
        axes[0].bar(x + (i - 1) * 0.27, [se[k][ph] for ph in phases], 0.27, label=lab, color=c)
    axes[0].set_xticks(x, ["1–10", "11–30", "31–60"])
    axes[0].set_xlabel("номер карточки")
    axes[0].set_title("«Интересно» по ходу сессии")
    axes[0].legend(frameon=False, fontsize=8)
    vals = [ex[k]["AUC 4–5★ против 1–2★"] for k in keys]
    axes[1].bar(labels, vals, color=[BASE, MUTED, OURS])
    axes[1].set_ylim(0.5, 0.7)
    axes[1].tick_params(axis="x", labelrotation=15)
    axes[1].set_title("Понравится (AUC)")
    for i, v in enumerate(vals):
        axes[1].text(i, v, num(v, 3), ha="center", va="bottom", fontsize=8)
    figure(
        fig,
        f"Слева: имитация сессии, 500 игроков — за 60 карточек реранкер находит "
        f"{num(se[keys[2]]['всего из 60'], 2)} интересных игр против {num(se[keys[0]]['всего из 60'], 2)} "
        "у популярного, и выигрыш растёт с каждым ответом. Справа: игры, которые модель ставит выше, чаще "
        "оценены на 4–5★.",
    )
    h2("Потолок «понравится»")
    p(
        "Мы проверили, можно ли угадывать «понравится» лучше. Даже векторы, обученные прямо на 2,3 млн оценок, "
        "почти не угадывают личный вкус: единицы в отзывах ставят за рекламу и баги, а не «не мой жанр». "
        "На публичных данных потолок — около 71%, и почти весь он — качество игры."
    )
    lab = [("популярность", 0.547), ("вкус по сыгранному", 0.537), ("вкус по оценкам", 0.527),
           ("средний рейтинг", 0.703), ("байесовское среднее", 0.704), ("доля единиц", 0.706), ("модель «понравится»", 0.712)]  # fmt: skip
    fig, ax = plt.subplots(figsize=(7.5, 3.2))
    hbar(
        ax, [a for a, _ in lab], [b for _, b in lab], [BASE, BASE, BASE, OURS, OURS, OURS, ACCENT], lambda v: num(v, 3)
    )
    ax.axvline(0.5, color="#5C6470", lw=1, ls="--")
    ax.set_xlim(0.45, 0.76)
    ax.set_title("Что угадывает «понравится» (AUC, 5 000 авторов)")
    figure(
        fig,
        "Серые — сигналы вкуса: почти монетка (0,5 — пунктир). Синие — качество игры. Оранжевая — лучшая "
        "модель «понравится» на всех признаках: лишь на 0,01 выше одного качества.",
    )
    story.append(PageBreak())


# --- 5–6. синтетика -----------------------------------------------------------------------------------------
def synth_world():
    h1("6. Синтетический мир платформы")
    p(
        "На публичных данных мы упёрлись в потолок: у Яндекса нет в открытом доступе главного — что игроку "
        "показали, сколько он играл, вернулся ли, почему отказался. Чтобы показать, что даст платформе её "
        "собственный датасет, мы построили <b>синтетический мир</b>: настоящий каталог и вкусы реальных игроков "
        "плюс то, чего в публичных данных нет."
    )
    box(
        "Это демонстрация механизма, а не измерение на живых людях. Мир откалиброван так, чтобы на «бедных» данных "
        "воспроизводить наши реальные цифры; устойчивы выводы о том, что помогает и что нет, а абсолютные проценты "
        "зависят от допущений."
    )
    h2("6.1. Из чего сделан мир")
    table([
        ["Из реальных данных", "Добавлено как допущение"],
        ["каталог 19 548 игр", "скрытая часть вкуса игры (85%) — её не видно по публичным векторам"],
        ["вкусовые векторы игр (наш гибрид, сжатый до 32 чисел)", "скрытая часть качества (60%)"],
        ["качество — байесовское среднее оценок", "плотность рекламы и технические проблемы игры, удобство на телефоне, сложность"],
        ["популярность — главная перекошена в популярное", "у игрока: телефон или компьютер, чувствительность к рекламе, навык, строгость"],
        ["98 937 игроков — вкус по истории реального игрока", "хит не по вкусу нравится редко (31%)"],
    ], [7.6, 8.9])  # fmt: skip
    h2("6.2. Как игрок решает")
    p("Для каждой пары «игрок × игра» мир считает <b>полезность</b>:")
    code(
        "полезность = 2,0 · вкус + 1,5 · качество − 0,5 · реклама · чувствительность − 0,5 · баги\n"
        "            − 1,0 · неудобно на телефоне − 2,4 · |сложность − навык| − строгость + настроение"
    )
    bullets([
        "<b>«Понравилась»</b> — полезность больше нуля: человек долго играл и вернулся через неделю.",
        "<b>«Интересно»</b> человек решает по карточке: видны вкус по обложке и жанрам и рейтинг, "
        "но не видны реклама, баги и скрытое качество. Поэтому открытая игра может не понравиться.",
        "<b>Настроение</b> — случайная часть, которую не знает никто: из-за неё даже идеальная модель иногда ошибается.",
    ])  # fmt: skip
    table([
        ["Параметр мира", "Значение", "Что значит"],
        ["hidden_taste", "0,85", "доля вкуса игры, не видная по публичным данным"],
        ["hidden_quality", "0,6", "доля качества, не видная по оценкам"],
        ["taste_weight", "2,0", "вес вкуса в полезности"],
        ["quality_weight", "1,5", "вес качества"],
        ["ads_weight, tech_weight", "0,5", "вред рекламы и багов"],
        ["mobile_weight", "1,0", "вред неудобного управления на телефоне"],
        ["difficulty_weight", "0,8 (× 3)", "вред сложности не по навыку"],
        ["noise_sd", "1,5", "разброс «настроения»"],
        ["like_rate_random", "0,32", "доля понравившихся среди случайных игр каталога"],
        ["card_taste_weight", "6,0", "насколько по карточке видно «моё / не моё»"],
        ["card_quality_weight", "0,4", "насколько на карточке виден рейтинг"],
        ["interest_rate_random", "0,15", "доля «интересно» среди случайных карточек"],
    ], [4.2, 2.3, 10.0])  # fmt: skip
    h2("6.3. Калибровка: мир повторяет реальность")
    p("Веса подобраны так, чтобы на «бедных» данных (только запущенные игры и оценки) мир давал наши реальные цифры:")
    real, world = [0.74, 0.70, 0.54], [0.739, 0.695, 0.533]
    fig, ax = plt.subplots(figsize=(7.5, 2.8))
    labels = ["доля 4–5★ среди оценок", "AUC качества", "AUC вкуса"]
    x = np.arange(3)
    b1 = ax.bar(x - 0.18, real, 0.36, color=BASE, label="реальные данные")
    b2 = ax.bar(x + 0.18, world, 0.36, color=OURS, label="синтетический мир")
    for b in [*b1, *b2]:
        ax.text(
            b.get_x() + b.get_width() / 2, b.get_height(), num(b.get_height(), 3), ha="center", va="bottom", fontsize=8
        )
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 0.9)
    ax.legend(frameon=False, fontsize=8)
    ax.set_title("Калибровка мира по реальным данным")
    figure(
        fig,
        "Три реальных числа, которые мир должен воспроизвести, и что он даёт. Совпадение — с точностью до 0,01.",
        13,
    )
    h2("6.4. Логи, которые платформа собирает сама")
    table([
        ["Лог", "Поля"],
        ["Показы", "игрок, игра, откуда (главная или 5% случайного трафика), открыл ли («интересно»)"],
        ["Исход игры", "минуты в игре, вышел ли за 30 секунд, вернулся ли через неделю"],
        ["Оценка и причина", "звёзды (иногда) и причина отказа: «не мой жанр», «реклама», «тормозит и баги», «неудобно на телефоне», «слишком сложно или скучно»"],
        ["Телеметрия игр", "плотность рекламы, технические проблемы, удобство на телефоне, сложность по прохождению уровней"],
        ["Контекст", "устройство игрока: телефон или компьютер"],
    ], [3.4, 13.1])  # fmt: skip
    story.append(PageBreak())


def session_diagram():
    fig, ax = plt.subplots(figsize=(10, 3.6))
    ax.axis("off")
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 3.6)
    boxes = [
        (0.2, 1.3, "Профиль игрока\n36 чисел + неуверенность", "#EEF3FF", OURS),
        (3.0, 1.3, "Вероятность «понравится»\nдля каждой из 20 тыс. игр", "#EEF3FF", OURS),
        (5.8, 1.3, "Карточка с наибольшей\nвероятностью", "#EEF3FF", OURS),
        (5.8, -0.05, "Ответ: пролистал / открыл,\nминуты, выход за 30 с, звёзды,\nпричина отказа", "#FFF1E6", ACCENT),
    ]  # fmt: skip
    for x, y, text, fc, ec in boxes:
        ax.add_patch(FancyBboxPatch((x, y + 0.25), 2.4, 1.2, boxstyle="round,pad=0.05", fc=fc, ec=ec, lw=1.2))
        ax.text(x + 1.2, y + 0.85, text, ha="center", va="center", fontsize=8)
    for a, b in (((2.65, 2.15), (2.95, 2.15)), ((5.45, 2.15), (5.75, 2.15))):
        ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=12, color=OURS))
    ax.add_patch(FancyArrowPatch((7.0, 1.5), (7.0, 1.25), arrowstyle="-|>", mutation_scale=12, color=ACCENT))
    ax.annotate(
        "",
        xy=(1.4, 1.5),
        xytext=(5.75, 0.75),
        arrowprops=dict(arrowstyle="-|>", color=ACCENT, connectionstyle="arc3,rad=-0.25"),
    )
    ax.text(1.3, 0.55, "байесовское обновление:\nответ учит свою часть профиля", ha="center", fontsize=8, color=ACCENT)
    ax.text(
        0.2,
        3.35,
        "Профиль = вкус (32) + строгость + чувствительность к рекламе + навык (2)",
        fontsize=8.5,
        fontweight="bold",
    )
    figure(
        fig,
        "Цикл адаптивной сессии: один шаг — умножение матрицы игр на вектор профиля и короткое обновление "
        "профиля, 0,1 мс на карточку.",
    )


def synth_model():
    h1("7. Адаптивная модель на данных платформы")
    p(
        "Модель платформы видит только логи — истинных вкусов и полезностей мира она не знает. Для каждой пары "
        "«игрок × игра» она считает вероятность «понравится»:"
    )
    code(
        "P(понравится) = σ( ⟨профиль игрока, признаки игры⟩ + качество игры + телеметрия )\n\n"
        "признаки игры  = [вектор вкуса (32), 1, реклама, сложность, сложность²]\n"
        "профиль игрока = [вкус (32), строгость, чувствительность к рекламе, навык (2)]"
    )
    bullets([
        "<b>Векторы и качество игр</b> стартуют с публичных и дообучаются на логах 60 000 игроков.",
        "<b>Профиль нового игрока</b> неизвестен: модель держит его как распределение — среднее и неуверенность. "
        "Старт — средний профиль игроков, выбравших те же жанры.",
        "<b>После каждого ответа</b> — байесовское обновление (онлайн-логистическая регрессия). Ответ учит только "
        "свою часть профиля: «не мой жанр» — вкус, «реклама» — чувствительность к рекламе; пролистанная карточка — "
        "только вкус и строгость (человек решает по обложке, не видя рекламы и сложности).",
        "<b>Личный навык против сложности</b> мы тоже проверили — он не окупился (−0,6 п.п.): два лишних числа "
        "профиля по нескольким сыгранным играм оцениваются шумно. В лучшей модели его нет.",
        "<b>Честный сигнал.</b> Сразу после игры платформа знает только минуты, выход за 30 секунд и звёзды; модель "
        "переводит их в вероятность «понравилось» по историческим логам. Возврат через неделю в сессии не известен.",
        "<b>Неуверенность</b> подбирается на отдельных игроках: слишком маленькая — профиль не двигается, слишком "
        "большая — модель «разносит» после первых ответов.",
    ])  # fmt: skip
    session_diagram()
    story.append(PageBreak())


def synth_results():
    h1("8. Результаты на синтетике")
    v1 = pd.DataFrame(load("synth-60000.json")["summary"]).set_index("выдача")
    order = [("популярность", "популярность", BASE), ("сейчас: публичные векторы + «интересно»", "наш подход на публичных данных", MUTED),
             ("только «интересно»", "адаптивная: только «интересно»", "#9DB8F5"), ("+ исход игры", "+ исход игры", "#7AA0F2"),
             ("+ телеметрия и устройство", "+ телеметрия и устройство", "#5587EF"), ("+ причины отказа", "+ причины отказа", OURS),
             ("+ 5% случайного трафика", "+ 5% случайного трафика", OURS)]  # fmt: skip
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    hbar(
        ax,
        [b for _, b, _ in order],
        [v1.loc[a, "понравилась, все"] for a, _, _ in order],
        [c for *_, c in order],
        lambda v: pct(v, 1),
        "доля понравившихся карточек",
    )
    ax.set_title("Лестница данных: что даёт каждый вид данных платформы")
    figure(
        fig,
        "60 000 игроков в логах, 1 000 новых игроков по 30 карточек. Самый ценный вид данных — исход игры: "
        "модель на одних кликах учится тому, что открывают, а не тому, что нравится.",
    )

    v2 = load("synth-v2-60000.json")
    sm = pd.DataFrame(v2["summary"]).set_index("выдача")
    rows = [("популярность", "популярность", BASE), ("сейчас: публичные векторы + «интересно»", "наш подход (публичные данные)", MUTED),
            ("как в #18: возврат через неделю известен сразу", "возврат через неделю известен сразу", "#9DB8F5"),
            ("честно: сразу видны минуты и выход за 30 с", "честно: минуты и выход за 30 с", "#7AA0F2"),
            ("+ звёзды, если поставил", "+ звёзды", "#5587EF"),
            ("+ личная чувствительность к рекламе", "+ личная чувствительность к рекламе", ACCENT),
            ("+ сложность игры и личный навык", "+ сложность и личный навык", OURS),
            ("+ сложность игры и личный навык, без обновления профиля", "то же без обновления профиля", MUTED)]  # fmt: skip
    vals = [sm.loc[a, "понравилась"] for a, _, _ in rows]
    ci = [tuple(float(x) for x in sm.loc[a, "95% интервал"].split("–")) for a, _, _ in rows]
    err = np.array([[v - lo, hi - v] for v, (lo, hi) in zip(vals, ci, strict=True)]).T
    fig, ax = plt.subplots(figsize=(7.5, 4.0))
    y = np.arange(len(rows))[::-1]
    ax.barh(
        y, vals, color=[c for *_, c in rows], height=0.65, xerr=err, error_kw=dict(ecolor="#333", lw=0.8, capsize=2)
    )
    ax.set_yticks(y, [b for _, b, _ in rows])
    for yy, v in zip(y, vals, strict=True):
        ax.text(v + 0.01, yy, pct(v, 1), va="center", fontsize=7.5)
    ax.set_xlim(0, 1.08)
    ax.grid(axis="y", visible=False)
    ax.set_title("Улучшения модели: доля понравившихся с 95% интервалами")
    figure(
        fig,
        "3 000 новых игроков — интервалы ±0,3 п.п. Лучшая модель (оранжевая) — 93,2%: честный сигнал, звёзды "
        "и личная чувствительность к рекламе. Личный навык против сложности не окупился.",
    )

    df = pd.DataFrame(v2["differences"])
    lab = ["возврат через неделю → честно", "+ звёзды", "+ чувствительность к рекламе", "+ навык и сложность",
           "адаптивность (обновление профиля)"]  # fmt: skip
    lo_hi = [tuple(float(x.replace("+", "")) for x in s.split("…")) for s in df["95% интервал, п.п."]]
    mid = df["разница, п.п."].to_numpy()
    fig, ax = plt.subplots(figsize=(7.5, 2.8))
    y = np.arange(len(lab))[::-1]
    for yy, m, (lo, hi) in zip(y, mid, lo_hi, strict=True):
        c = GOOD if lo > 0 else (ACCENT if hi < 0 else BASE)
        ax.plot([lo, hi], [yy, yy], color=c, lw=3, solid_capstyle="round")
        ax.scatter([m], [yy], color=c, zorder=3)
        ax.text(hi + 0.15, yy, (f"+{num(m, 2)}" if m > 0 else num(m, 2)) + " п.п.", va="center", fontsize=8)
    ax.axvline(0, color="#5C6470", lw=1)
    ax.set_yticks(y, lab)
    ax.set_xlabel("разница, процентные пункты (95% интервал)")
    ax.set_xlim(-1.5, 5.5)
    ax.grid(axis="y", visible=False)
    ax.set_title("Что даёт каждый шаг: парные сравнения на тех же игроках")
    figure(
        fig,
        "Зелёное — значимый плюс, оранжевое — значимый минус, серое — в пределах шума. Сравнения на общих "
        "случайных числах: одна пара «игрок × игра» получает одно и то же «настроение» во всех сценариях. "
        "Для платформы 1 п.п. — тысячи довольных игроков.",
    )

    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4))
    best, frozen = (
        sm.loc["+ сложность игры и личный навык"],
        sm.loc["+ сложность игры и личный навык, без обновления профиля"],
    )
    x = np.arange(2)
    axes[0].bar(
        x - 0.18, [frozen["карточки 1–10"], frozen["карточки 11–30"]], 0.36, color=MUTED, label="без обновления"
    )
    axes[0].bar(x + 0.18, [best["карточки 1–10"], best["карточки 11–30"]], 0.36, color=OURS, label="с обновлением")
    axes[0].set_xticks(x, ["карточки 1–10", "карточки 11–30"])
    axes[0].set_ylim(0.8, 0.96)
    axes[0].legend(frameon=False, fontsize=8)
    axes[0].set_title("Адаптивность держит качество до конца сессии")
    for xx, a, b in zip(x, [frozen["карточки 1–10"], frozen["карточки 11–30"]], [best["карточки 1–10"], best["карточки 11–30"]], strict=True):  # fmt: skip
        axes[0].text(xx - 0.18, a, pct(a, 1), ha="center", va="bottom", fontsize=7.5)
        axes[0].text(xx + 0.18, b, pct(b, 1), ha="center", va="bottom", fontsize=7.5)
    v20 = pd.DataFrame(load("synth-20000.json")["summary"]).set_index("выдача")
    for name, c in (("+ 5% случайного трафика", OURS), ("только «интересно»", BASE)):
        axes[1].plot(
            [20, 60],
            [v20.loc[name, "понравилась, все"], v1.loc[name, "понравилась, все"]],
            "-o",
            color=c,
            label="самый богатый сценарий" if c == OURS else "только «интересно»",
        )
    axes[1].set_xticks([20, 60], ["20 тыс.", "60 тыс."])
    axes[1].set_xlabel("игроков в логах")
    axes[1].yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    axes[1].legend(frameon=False, fontsize=8)
    axes[1].set_title("Больше логов — лучше векторы игр")
    figure(
        fig,
        "Слева: без обновления профиля к концу сессии выдача проседает, с обновлением — нет (+4 п.п.). "
        "Справа: объём логов платформы напрямую поднимает качество — векторы игр начинают знать скрытый вкус.",
    )

    conf = pd.DataFrame(v2["confidence"])
    cb = conf[(conf["выдача"] == "+ личная чувствительность к рекламе") & (conf["доля карточек"] >= 0.01)]
    fig, ax = plt.subplots(figsize=(7.5, 3.4))
    ax.plot(cb["доля карточек"], cb["понравилась"], "-o", color=OURS)
    for _, r in cb.iterrows():
        if r["доля карточек"] > 0.05:
            ax.annotate(
                f"порог {num(r['порог уверенности'], 2)}",
                (r["доля карточек"], r["понравилась"]),
                xytext=(5, -10),
                textcoords="offset points",
                fontsize=7,
            )
    ax.axhline(0.95, color=ACCENT, ls="--", lw=1)
    ax.text(0.02, 0.952, "95%", color=ACCENT, fontsize=8)
    ax.set_xlabel("доля карточек, где модель уверена выше порога")
    ax.set_ylabel("доля понравившихся")
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title("Где выходит 95%: точность против охвата")
    figure(
        fig,
        "Модель знает свою уверенность. Если показывать игру только при уверенности ≥ 0,6, нравится 95,2% "
        "карточек при 84% охвата; в остальных слотах — проверенный хит или вопрос игроку.",
    )
    h2("Что собирать платформе — по убыванию пользы")
    bullets([
        "<b>Исход игры:</b> минуты, выход за 30 секунд, возврат через день и неделю — правильная метка «понравилась».",
        "<b>Объём:</b> чем больше игроков с показами, тем лучше векторы игр знают скрытый вкус — с 20 до 60 тыс. игроков в логах доля понравившихся выросла с 88% до 92%.",
        "<b>Телеметрия игр и устройство:</b> реклама, баги, удобство на телефоне.",
        "<b>Причины отказа:</b> отделяют «не мой жанр» от «плохая игра», чтобы вкус не учился на шуме.",
        "<b>Небольшой случайный трафик (1–5%):</b> несмещённые метки и честная оценка выдачи.",
    ])  # fmt: skip
    story.append(PageBreak())


def conclusions():
    h1("9. Выводы и ограничения")
    h2("Что получилось")
    bullets([
        "На публичных данных: персональная выдача угадывает у 80% игроков против 58% у популярного, в длинном хвосте — "
        "вчетверо чаще, в имитации сессии находит на 48% больше интересных игр.",
        "Выбор карточки — обученная модель (LightGBM поверх поиска по векторам) с поправкой на качество игры и "
        "правилами разнообразия: серий клонов вчетверо меньше.",
        "«Понравится» на публичных данных почти целиком определяется качеством игры — потолок около 71%.",
        "На синтетике с данными платформы адаптивная модель даёт 93,2% понравившихся, 95% — при пороге уверенности, "
        "0,1 мс на карточку.",
    ])  # fmt: skip
    h2("Ограничения — честно")
    bullets([
        "«Сыграл» в данных не равно «понравилось»: короткие сессии не отличить от любимых игр.",
        "Игроки найдены через таблицы лидеров — выборка смещена к активным.",
        "Игроки играют в то, что Яндекс показал на главной, — отсюда сила популярности в офлайн-проверке.",
        "Синтетика — демонстрация механизма: абсолютные проценты зависят от допущений мира; устойчивы выводы о том, "
        "какие данные и параметры помогают.",
        "Главная проверка впереди — живые люди: доля «интересно» и «понравилось» на демо-стенде.",
    ])  # fmt: skip
    h2("Где подробности")
    bullets([
        "<font face='DejaVu-Mono'>docs/dataset.md</font> — анализ датасета и все эксперименты на реальных данных.",
        "<font face='DejaVu-Mono'>docs/synthetic.md</font> — синтетический мир и адаптивная модель.",
        "<font face='DejaVu-Mono'>src/recommender/</font> — код модели, <font face='DejaVu-Mono'>src/recommender/synth/</font> — синтетика.",
    ])  # fmt: skip


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("DejaVu", 7.5)
    canvas.setFillColor(colors.HexColor("#8A93A0"))
    canvas.drawString(2 * cm, 1.2 * cm, "Во что сыграть дальше? · датасет, модель и синтетика")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, str(doc.page))
    canvas.restoreState()


def main() -> None:
    title_page()
    sources()
    fields()
    data_charts()
    model_section()
    evaluation_section()
    synth_world()
    synth_model()
    synth_results()
    conclusions()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                            bottomMargin=1.8 * cm, title="Во что сыграть дальше? Датасет, модель и синтетика",
                            author="Crows from HSE")  # fmt: skip
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"{OUT}: {fig_no[0]} рисунков")


if __name__ == "__main__":
    main()
