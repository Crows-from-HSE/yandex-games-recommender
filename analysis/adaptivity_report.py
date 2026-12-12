"""PDF-отчёт по адаптивности модели на 15 интерактивных сессиях LLM-агентов.

Запуск из корня репо (данные и описания персон лежат в docs/data/adaptivity_sessions.json):
    uv run --with matplotlib --with reportlab python analysis/adaptivity_report.py
"""

from __future__ import annotations

import json
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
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
DATA_PATH = ROOT / "docs" / "data" / "adaptivity_sessions.json"
OUT = ROOT / "docs" / "adaptivity.pdf"
FIG = Path(tempfile.mkdtemp(prefix="adaptivity-report-"))

OURS, BASE, MUTED, ACCENT, GOOD, SEQ = "#2F6FED", "#9AA4B2", "#C9D1DC", "#E8590C", "#2B8A3E", "#7048E8"
OURS_LIGHT = "#8AB4F8"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 8.5,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titleweight": "bold",
        "axes.titlesize": 9.5,
        "axes.grid": True,
        "grid.alpha": 0.25,
        "axes.axisbelow": True,
        "figure.dpi": 200,
        "savefig.bbox": "tight",
    }
)

FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
pdfmetrics.registerFont(TTFont("DejaVu", str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Mono", str(FONT_DIR / "DejaVuSansMono.ttf")))
pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu", boldItalic="DejaVu-Bold")

S = {
    "title": ParagraphStyle("title", fontName="DejaVu-Bold", fontSize=20, leading=25, spaceAfter=8),
    "subtitle": ParagraphStyle("subtitle", fontName="DejaVu", fontSize=10.5, leading=14.5, textColor="#555E6B"),
    "h1": ParagraphStyle("h1", fontName="DejaVu-Bold", fontSize=14.5, leading=18.5, spaceBefore=8, spaceAfter=6),
    "h2": ParagraphStyle("h2", fontName="DejaVu-Bold", fontSize=11, leading=14, spaceBefore=8, spaceAfter=4),
    "p": ParagraphStyle("p", fontName="DejaVu", fontSize=9.2, leading=13, spaceAfter=5),
    "li": ParagraphStyle("li", fontName="DejaVu", fontSize=9.0, leading=12.8, leftIndent=12, bulletIndent=2),
    "cap": ParagraphStyle(
        "cap", fontName="DejaVu", fontSize=7.8, leading=10, textColor="#555E6B", alignment=TA_CENTER, spaceAfter=8
    ),
    "cell": ParagraphStyle("cell", fontName="DejaVu", fontSize=7.2, leading=9.4),
    "cellb": ParagraphStyle("cellb", fontName="DejaVu-Bold", fontSize=7.2, leading=9.4),
    "box": ParagraphStyle(
        "box",
        fontName="DejaVu",
        fontSize=9.2,
        leading=13,
        backColor="#EEF3FF",
        borderColor="#2F6FED",
        borderWidth=0.6,
        borderPadding=7,
        spaceBefore=4,
        spaceAfter=9,
    ),
    "warn": ParagraphStyle(
        "warn",
        fontName="DejaVu",
        fontSize=9.2,
        leading=13,
        backColor="#FFF4E6",
        borderColor="#E8590C",
        borderWidth=0.6,
        borderPadding=7,
        spaceBefore=4,
        spaceAfter=9,
    ),
}

story: list = []
fig_no = [0]


def num(x: float, digits: int = 1) -> str:
    q = Decimal(str(x)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f"{q:,.{digits}f}".replace(",", " ").replace(".", ",")


def pct(x: float, digits: int = 1) -> str:
    return num(100 * x, digits) + "%"


def h1(t: str) -> None:
    story.append(Paragraph(t, S["h1"]))


def h2(t: str) -> None:
    story.append(Paragraph(t, S["h2"]))


def p(t: str) -> None:
    story.append(Paragraph(t, S["p"]))


def box(t: str, style: str = "box") -> None:
    story.append(Paragraph(t, S[style]))


def bullets(items: list[str]) -> None:
    for it in items:
        story.append(Paragraph(it, S["li"], bulletText="•"))
    story.append(Spacer(1, 4))


def figure(fig, caption: str, width_cm: float = 16.4) -> None:
    fig_no[0] += 1
    path = FIG / f"fig{fig_no[0]:02d}.png"
    fig.savefig(path)
    plt.close(fig)
    w, h = fig.get_size_inches()
    img = Image(str(path), width=width_cm * cm, height=width_cm * cm * h / w)
    story.append(KeepTogether([img, Paragraph(f"Рис. {fig_no[0]}. {caption}", S["cap"])]))


def table(rows: list[list], widths: list[float], header: bool = True, bold_rows: tuple[int, ...] = ()) -> None:
    data = [
        [Paragraph(str(c), S["cellb"] if (header and i == 0) or i in bold_rows else S["cell"]) for c in r]
        for i, r in enumerate(rows)
    ]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1 if header else 0)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D5DBE3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.3),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAEFF6")))
    for i in bold_rows:
        style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#EEF3FF")))
    t.setStyle(TableStyle(style))
    story.append(t)
    story.append(Spacer(1, 7))


def hit_flags(steps: list[dict]) -> np.ndarray:
    return np.array([1.0 if s["answer"] == "interesting" else 0.0 for s in steps], dtype=float)


def exact_flags(steps: list[dict]) -> np.ndarray:
    return np.array([1.0 if s["match"] == 2 else 0.0 for s in steps], dtype=float)


def build_pdf(sessions: list[dict], n_steps: int) -> None:
    cold = [s for s in sessions if s["group"] == "cold"]

    p_mat = np.array([hit_flags(s["personal"]) for s in sessions])
    b_mat = np.array([hit_flags(s["base"]) for s in sessions])
    p_ex_mat = np.array([exact_flags(s["personal"]) for s in sessions])
    b_ex_mat = np.array([exact_flags(s["base"]) for s in sessions])

    latencies = [step["latency_ms"] for s in sessions for step in s["personal"] if step.get("latency_ms")]
    p50_ms = float(np.percentile(latencies, 50))
    p95_ms = float(np.percentile(latencies, 95))

    p_last5 = float(p_mat[:, 15:].mean())
    b_last5 = float(b_mat[:, 15:].mean())
    cold_p = np.array([hit_flags(s["personal"]) for s in cold])
    cold_b = np.array([hit_flags(s["base"]) for s in cold])

    # --- Титул и главные выводы ---------------------------------------------------------------------------
    story.append(Paragraph("Тестирование адаптивности выдачи: 15 живых сессий", S["title"]))
    story.append(
        Paragraph(
            "Оценка итоговой модели (model-2026-12-12: 19 548 игр, LightGBM + SASRec) через живой FastAPI-стенд "
            "на 15 интерактивных сессиях LLM-персон (агенты на базе Gemini Flash / Hydrogen), 20 карточек на сессию, "
            "сравнение персональной выдачи с базовой.",
            S["subtitle"],
        )
    )
    story.append(Spacer(1, 10))

    box(
        f"<b>Главный итог по всем 15 сессиям (300 карточек):</b> "
        f"персональная выдача дала <b>{int(p_mat.sum())}/300 ({pct(p_mat.mean())})</b> релевантных игр "
        f"против <b>{int(b_mat.sum())}/300 ({pct(b_mat.mean())})</b> у базовой выдачи "
        f"(<b>+{num(100 * (p_mat.mean() - b_mat.mean()))} п.п.</b>, относительный рост "
        f"<b>+{num(100 * (p_mat.mean() / b_mat.mean() - 1), 0)}%</b>). "
        f"Точных попаданий в нишу (match = 2): <b>{int(p_ex_mat.sum())}</b> против <b>{int(b_ex_mat.sum())}</b>. "
        f"Доля релевантных на шагах 16–20 (по оценке агента, после адаптации): <b>{pct(p_last5)}</b> "
        f"против <b>{pct(b_last5)}</b> у базовой. "
        f"На 9 холодных стартах без жанров персональная модель обходит базовую более чем в 2 раза "
        f"(<b>{pct(cold_p.mean())}</b> против <b>{pct(cold_b.mean())}</b>). "
        f"Время полного HTTP-запроса от клиента до сервера и обратно (сеть + SQLite + профиль + объяснение): "
        f"медиана <b>{num(p50_ms, 1)} мс</b>, p95 = <b>{num(p95_ms, 1)} мс</b> "
        f"(сама модель считает карточку с профилем и объяснением за ~15 мс, см. <code>docs/dataset.md</code>)."
    )

    h1("1. Методика и состав тестовых персон")
    p(
        "Каждый сценарий запускался против реального FastAPI-сервера с финальными артефактами v6. "
        "Роль игрока выполнял отдельный LLM-агент на модели <b>Gemini Flash (Hydrogen)</b>: в системном промпте "
        "ему задавался вкус конкретной персоны, а на каждом шаге он видел только карточку (название, жанры, описание) "
        "и возвращал ответ «интересно» или «неинтересно» с оценкой попадания (<b>2</b> — точно в нишу, "
        "<b>1</b> — смежная игра по духу, <b>0</b> — мимо). Для честного сравнения тот же агент оценивал 20 карточек "
        "базовой выдачи (<code>mode=base</code>) с теми же стартовыми жанрами. Полные логи сессий, описания персон "
        "и шаблон промпта сохранены в <code>docs/data/adaptivity_sessions.json</code>. "
        "<b>Важно:</b> это живой интерактивный тест адаптации, а не офлайн-протокол <code>Precision@5</code> "
        "из ТЗ (где метрика считается по заранее размеченной отложенной выборке)."
    )
    bullets(
        [
            "<b>9 холодных стартов без жанров (<code>genres=[]</code>):</b> танки, дрифт/машины, головоломки, "
            "Майнкрафт/Нубик, одевалки, зомби-шутеры, обби/паркур, хорроры, шахматы/карты.",
            "<b>5 стартов с выбранными жанрами:</b> 3 прямые пары к холодному старту (танки, гонки, головоломки) "
            "+ стратегии (Tower Defense) и «Три в ряд».",
            "<b>1 стресс-тест смены вкуса на лету:</b> на онбординге выбраны «Гоночные игры», но игрок "
            "отклоняет все гонки и ищет головоломки.",
        ]
    )

    # --- Рис. 1: Динамика адаптации по окнам шагов --------------------------------------------------------
    h1("2. Как модель адаптируется по ходу сессии")
    windows = [(0, 5, "1–5"), (5, 10, "6–10"), (10, 15, "11–15"), (15, 20, "16–20")]
    fig, axes = plt.subplots(1, 2, figsize=(9.4, 3.3), sharey=True)
    x = np.arange(len(windows))
    w = 0.36

    for ax, title, pm, bm in (
        (axes[0], "Все 15 сессий (доля «интересно»)", p_mat, b_mat),
        (axes[1], "9 холодных стартов без жанров", cold_p, cold_b),
    ):
        p_vals = [100 * pm[:, a:b].mean() for a, b, _ in windows]
        b_vals = [100 * bm[:, a:b].mean() for a, b, _ in windows]
        bars_p = ax.bar(x - w / 2, p_vals, w, label="Наша модель (personal)", color=OURS)
        bars_b = ax.bar(x + w / 2, b_vals, w, label="Базовая (base)", color=BASE)
        for bars in (bars_p, bars_b):
            for rect in bars:
                h_val = rect.get_height()
                ax.text(rect.get_x() + rect.get_width() / 2, h_val + 1.5, f"{h_val:.0f}%", ha="center", fontsize=7.5)
        ax.set_xticks(x, [lbl for _, _, lbl in windows])
        ax.set_xlabel("Номера карточек в сессии")
        ax.set_title(title)
        ax.set_ylim(0, 82)
    axes[0].set_ylabel("Доля релевантных карточек, %")
    axes[0].legend(frameon=False, loc="upper left", fontsize=8)
    fig.tight_layout()
    cold_start = 100 * cold_p[:, 0:5].mean()
    cold_end = 100 * cold_p[:, 15:20].mean()
    base_end = 100 * cold_b[:, 15:20].mean()
    figure(
        fig,
        f"Рост доли релевантных карточек по ходу сессии. На холодном старте без жанров базовая выдача "
        f"остаётся на уровне {base_end:.0f}%, а персональная модель разгоняется с {cold_start:.0f}% "
        f"на шагах 1–5 до {cold_end:.0f}% на шагах 16–20.",
    )

    # --- Рис. 2: Все 15 персон (horizontal bar chart) -----------------------------------------------------
    order = sorted(
        sessions,
        key=lambda s: (
            sum(1 for x in s["personal"] if x["answer"] == "interesting")
            - sum(1 for x in s["base"] if x["answer"] == "interesting"),
            sum(1 for x in s["personal"] if x["answer"] == "interesting"),
        ),
    )
    labels = [s["name"] for s in order]
    p_exact = np.array([sum(1 for x in s["personal"] if x["match"] == 2) for s in order])
    p_near = np.array(
        [sum(1 for x in s["personal"] if x["answer"] == "interesting" and x["match"] == 1) for s in order]
    )
    b_hits = np.array([sum(1 for x in s["base"] if x["answer"] == "interesting") for s in order])
    y = np.arange(len(order))

    fig, ax = plt.subplots(figsize=(9.5, 5.4))
    bh = 0.38
    ax.barh(y + bh / 2, p_exact, bh, color=OURS, label="Personal: точно в нишу (match=2)")
    ax.barh(y + bh / 2, p_near, bh, left=p_exact, color=OURS_LIGHT, label="Personal: смежная игра (match=1)")
    ax.barh(y - bh / 2, b_hits, bh, color=BASE, label="Base: релевантные (match≥1)")
    for i, s in enumerate(order):
        tot_p = int(p_exact[i] + p_near[i])
        tot_b = int(b_hits[i])
        first_hit = next((st["position"] for st in s["personal"] if st["answer"] == "interesting"), None)
        tag = f"{tot_p}/20 (хит #{first_hit})" if first_hit else f"{tot_p}/20"
        ax.text(tot_p + 0.3, y[i] + bh / 2, tag, va="center", fontsize=7.0, color="#1B3A7A", fontweight="bold")
        ax.text(tot_b + 0.3, y[i] - bh / 2, f"{tot_b}/20", va="center", fontsize=6.8, color="#555E6B")
    ax.set_yticks(y, labels, fontsize=7.5)
    ax.set_xlim(0, 24.5)
    ax.set_xlabel("Число релевантных карточек из 20")
    ax.set_title("Сравнение по всем 15 персонам: персональная выдача против базовой")
    ax.legend(frameon=False, loc="lower right", fontsize=7.5)
    fig.tight_layout()
    figure(
        fig,
        "Попадания из 20 карточек по каждой персоне (отсортировано по отрыву от базовой выдачи). "
        "В скобках указан номер шага первого попадания в персональной сессии.",
    )

    # --- Рис. 3: Прямое сравнение 3 пар (без жанров vs с жанрами) -----------------------------------------
    h1("3. Влияние онбординга и смена механизма выбора")
    by_id = {s["id"]: s for s in sessions}
    pairs = [
        ("Танки", "tanks_cold", "tanks_genres"),
        ("Гонки и дрифт", "drift_cold", "drift_genres"),
        ("Головоломки", "puzzles_cold", "puzzles_genres"),
    ]
    steps_x = np.arange(1, n_steps + 1)
    fig, axes = plt.subplots(1, 3, figsize=(9.5, 3.0), sharey=True)
    for ax, (title, cid, gid) in zip(axes, pairs, strict=True):
        ax.plot(steps_x, np.cumsum(hit_flags(by_id[gid]["personal"])), color=GOOD, lw=2.0, label="Personal + жанр")
        ax.plot(steps_x, np.cumsum(hit_flags(by_id[cid]["personal"])), color=OURS, lw=2.0, label="Personal (с нуля)")
        ax.plot(
            steps_x,
            np.cumsum(hit_flags(by_id[gid]["base"])),
            color=BASE,
            lw=1.4,
            ls="--",
            label="Base + жанр",
        )
        ax.plot(
            steps_x,
            np.cumsum(hit_flags(by_id[cid]["base"])),
            color=MUTED,
            lw=1.4,
            ls=":",
            label="Base (с нуля)",
        )
        ax.set_title(title)
        ax.set_xlabel("Шаг сессии")
        ax.set_xlim(1, n_steps)
        ax.set_ylim(0, 20)
    axes[0].set_ylabel("Накоплено релевантных игр")
    axes[0].legend(frameon=False, loc="upper left", fontsize=7.0)
    fig.tight_layout()
    figure(
        fig,
        "Накопленное число релевантных игр в трёх парах «без жанров vs с жанрами». "
        "В «Танках» даже с жанрами базовая выдача даёт лишь 2/20 (много не-танковых боевиков), "
        "а наша модель выходит на 13/20 (9 точных танков); с нуля без жанров — 8/20 против 2/20.",
    )

    # --- Рис. 4: Основания выбора (basis) по окнам --------------------------------------------------------
    bases = [
        ("popular", "Популярное", BASE),
        ("genres", "Жанры", "#74C0FC"),
        ("preferences", "Предпочтения (профиль)", OURS),
        ("history", "История (SASRec)", SEQ),
        ("quality", "Качество (оценки)", GOOD),
    ]
    fig, ax = plt.subplots(figsize=(8.6, 3.0))
    bottom = np.zeros(len(windows))
    for key, lbl, col in bases:
        vals = []
        for a, b, _ in windows:
            chunk = [st["basis"] for s in sessions for st in s["personal"][a:b]]
            vals.append(100.0 * sum(1 for v in chunk if v == key) / max(len(chunk), 1))
        arr = np.array(vals)
        ax.bar(x, arr, 0.55, bottom=bottom, color=col, label=lbl)
        for i, v in enumerate(arr):
            if v >= 9:
                ax.text(x[i], bottom[i] + v / 2, f"{v:.0f}%", ha="center", va="center", fontsize=7.5, color="white")
        bottom += arr
    ax.set_xticks(x, [f"Шаги {lbl}" for _, _, lbl in windows])
    ax.set_ylabel("Доля показов, %")
    ax.set_ylim(0, 102)
    ax.set_title("Эволюция основания выбора (Explanation.basis) по ходу 15 сессий")
    ax.legend(frameon=False, bbox_to_anchor=(1.01, 1.0), loc="upper left", fontsize=7.8)
    fig.tight_layout()
    figure(
        fig,
        "Переход механизма выдачи: на шагах 1–5 доминируют «Популярное» и «Жанры», "
        "к шагам 11–20 основную работу берут на себя «Предпочтения» и последовательность SASRec («История»).",
    )

    # --- Сводная таблица всех 15 сессий -------------------------------------------------------------------
    story.append(PageBreak())
    h1("4. Сводная таблица по 15 сессиям")
    rows = [
        [
            "Персона",
            "Старт",
            "1-й хит",
            "Personal\n(из 20)",
            "Base\n(из 20)",
            "Точных\nP / B",
            "Шаги 16–20\nP / B",
            "Слова вкуса (топ-3)",
        ]
    ]
    for s in sessions:
        p_h = sum(1 for st in s["personal"] if st["answer"] == "interesting")
        b_h = sum(1 for st in s["base"] if st["answer"] == "interesting")
        p_e = sum(1 for st in s["personal"] if st["match"] == 2)
        b_e = sum(1 for st in s["base"] if st["match"] == 2)
        first = next((f"#{st['position']}" for st in s["personal"] if st["answer"] == "interesting"), "—")
        p5 = sum(1 for st in s["personal"][15:] if st["answer"] == "interesting") / 5.0
        b5 = sum(1 for st in s["base"][15:] if st["answer"] == "interesting") / 5.0
        start_lbl = "без жанров" if not s["genres"] else ", ".join(s["genres"])
        kws = ", ".join(k["word"] for k in (s["final_profile"].get("keywords") or [])[:3]) or "—"
        rows.append(
            [
                escape(s["name"]),
                escape(start_lbl),
                first,
                f"<b>{p_h}</b>",
                str(b_h),
                f"{p_e} / {b_e}",
                f"{pct(p5, 0)} / {pct(b5, 0)}",
                escape(kws),
            ]
        )
    rows.append(
        [
            "Итого / среднее по 15 сессиям",
            "—",
            "—",
            f"{int(p_mat.sum())}/300\n({pct(p_mat.mean())})",
            f"{int(b_mat.sum())}/300\n({pct(b_mat.mean())})",
            f"{int(p_ex_mat.sum())} / {int(b_ex_mat.sum())}",
            f"{pct(p_last5, 0)} / {pct(b_last5, 0)}",
            f"p50={num(p50_ms, 1)} мс",
        ]
    )
    table(rows, [3.9, 1.9, 1.1, 1.7, 1.5, 1.5, 1.8, 3.0], bold_rows=(len(rows) - 1,))

    story.append(PageBreak())

    # --- Примеры rank_change для защиты -------------------------------------------------------------------
    h1("5. Конкретные примеры подъёма игры после ответа (для защиты)")
    p(
        "В условиях трека требуется объяснить на конкретном примере, почему до ответа игра была ниже, "
        "а после ответа поднялась наверх. Ниже — реальные зафиксированные скачки <code>rank_change</code> "
        "из наших 15 сессий (положительные и отрицательные ответы):"
    )
    rcs = []
    for s in sessions:
        for st in s["personal"]:
            rc = st.get("rank_change")
            if rc and rc.get("before") and st["answer"] == "interesting" and rc["before"] >= 10:
                rcs.append(
                    (
                        rc["before"],
                        s["name"],
                        st["position"],
                        st["title"],
                        rc["answer"]["answer"],
                        rc["answer"]["title"],
                        st["summary"],
                    )
                )
    rcs.sort(key=lambda t: -t[0])
    rc_rows = [["Сессия", "Шаг", "Поднявшаяся игра", "Место", "После какого ответа"]]
    seen_titles: set[str] = set()
    for before, sname, pos, title, ans, ans_title, _summary in rcs:
        if title in seen_titles:
            continue
        seen_titles.add(title)
        ans_ru = "«интересно»" if ans == "interesting" else "«неинтересно»"
        rc_rows.append(
            [
                escape(sname),
                f"#{pos}",
                escape(title),
                f"<b>{before} → 1</b>",
                f"{ans_ru} на «{escape(ans_title)}»",
            ]
        )
        if len(rc_rows) >= 9:
            break
    table(rc_rows, [3.7, 1.2, 4.0, 1.6, 5.9])

    # --- Подробные мини-отчёты по каждой из 15 сессий -----------------------------------------------------
    h1("6. Индивидуальные отчёты по всем 15 сессиям")
    rep_rows = [["Персона", "Итог P vs B", "Ход сессии и найденные игры"]]
    for s in sessions:
        p_h = sum(1 for st in s["personal"] if st["answer"] == "interesting")
        b_h = sum(1 for st in s["base"] if st["answer"] == "interesting")
        p_e = sum(1 for st in s["personal"] if st["match"] == 2)
        first = next((st for st in s["personal"] if st["answer"] == "interesting"), None)
        top_hits = [st["title"] for st in s["personal"] if st["match"] == 2][:3]
        if not top_hits:
            top_hits = [st["title"] for st in s["personal"] if st["answer"] == "interesting"][:3]
        if first:
            n_rej = first["position"] - 1
            narrative = (
                f"После {n_rej} «неинтересно» первое попадание на шаге #{first['position']} "
                f"(«{escape(first['title'])}»). "
            )
            if top_hits:
                narrative += "Пойманные игры: " + ", ".join(f"«{escape(t)}»" for t in top_hits) + "."
        else:
            narrative = (
                "За 20 шагов не встретилось ни одной игры целевой ниши — профиль остался без положительного якоря."
            )
        rep_rows.append(
            [
                f"<b>{escape(s['name'])}</b><br/><i>{escape(s['goal'])}</i>",
                f"P: <b>{p_h}/20</b> (точн. {p_e})<br/>B: {b_h}/20",
                narrative,
            ]
        )
    table(rep_rows, [4.8, 2.4, 9.2])

    # --- Честный разбор ограничений -----------------------------------------------------------------------
    story.append(Spacer(1, 6))
    h2("Честный разбор пограничных случаев и выводы")
    story.append(Spacer(1, 6))
    box(
        "<b>Где адаптация сработала сильнее всего:</b> как только игрок находит хотя бы одну «зацепку» "
        "(<code>tanks_cold</code> на шаге #10, <code>zombie_cold</code> на #2, <code>obby_cold</code> на #5, "
        "<code>puzzles_cold</code> на #7, <code>tabletop_cold</code> на #7), модель мгновенно перестраивает "
        "профиль и выходит на <b>80–100% точности</b> в последних 5 карточках (против 0–40% у базовой). "
        "В <code>tanks_genres</code> персонализация выделила именно танки внутри «Боевиков / Для мальчиков»: "
        "<b>9 точных танковых игр против 1</b> у популярного.<br/><br/>"
        "<b>Где проявились честные ограничения (3 из 15 сессий):</b> "
        "(1) в <code>minecraft_cold</code> и <code>horror_cold</code> без жанров за 20 шагов не попалось ни одного "
        "положительного сигнала — одними дизлайками модель не может угадать конкретную узкую нишу среди 25 жанров; "
        "(2) в <code>pivot_race_to_puzzle</code> стартовый <code>genre_seed</code> по «Гонкам» перевесил дизлайки — "
        "при ошибочном онбординге нужна смена жанров (кнопка «Сбросить профиль / выбрать жанры» в стенде). "
        "Направление улучшения для продакшена — добавить лёгкий exploration по непоказанным кластерам жанров, "
        "пока число лайков равно нулю.",
        style="warn",
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(OUT),
        pagesize=A4,
        leftMargin=2.0 * cm,
        rightMargin=2.0 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
        title="Тестирование адаптивности выдачи: 15 сессий",
    )
    doc.build(story)
    print(f"PDF saved to {OUT} ({OUT.stat().st_size // 1024} KB)")


def main() -> None:
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    build_pdf(raw["sessions"], int(raw["steps"]))


if __name__ == "__main__":
    main()
