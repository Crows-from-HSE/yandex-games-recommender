"""Графики для презентации на защите: PNG 1920×1080 на белом фоне, крупный шрифт.

Запуск из корня репо (модель — из релиза, см. docs/model-release.md):
    uv run --with matplotlib python analysis/pitch_charts.py [--artifacts data/release/model] [--out docs/pitch]

Что откуда:
- long_tail          — data/export/player_games.csv (выгрузка скрапера; без неё график пропускается);
- rank_change        — модель: та же выдача, что на панели стенда (место до ответа и после);
- precision5         — docs/data/precision5/results.json;
- offline            — таблица итоговой модели из docs/model.pdf, раздел 6;
- adaptivity         — docs/data/adaptivity_sessions.json;
- pipeline           — схема модели.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# Палитра: слоты 1–3 эталонной категориальной палитры (проверены на дальтонизм попарно).
MODEL = "#257de0"  # итоговая модель
POPULAR = "#f47230"  # популярность — базовая выдача
CATALOG = "#00b894"  # фиксированный порядок каталога
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
FAINT = "#c9c9c9"
TINT = "#eaf2fc"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 17, "text.color": TEXT,
    "axes.edgecolor": FAINT, "axes.labelcolor": MUTED, "axes.titlesize": 20, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.titlepad": 18, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 1, "axes.axisbelow": True,
    "xtick.color": MUTED, "ytick.color": MUTED, "xtick.major.size": 0, "ytick.major.size": 0,
    "legend.frameon": False, "figure.facecolor": "white", "savefig.facecolor": "white",
})  # fmt: skip

SIZE = (12, 6.75)  # 16:9
DPI = 160  # → 1920×1080


def save(fig, out: Path, name: str, note: str | None = None) -> None:
    if note:
        fig.text(0.012, 0.018, note, fontsize=12.5, color=MUTED, ha="left", va="bottom")
    path = out / f"{name}.png"
    fig.savefig(path, dpi=DPI)
    plt.close(fig)
    print(f"  {path.relative_to(ROOT)}")


def pct_axis(ax, top: float = 100) -> None:
    ax.set_ylim(0, top)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))


# --- 1. Анализ: длинный хвост ---------------------------------------------------------------------------------------
def long_tail(out: Path) -> None:
    path = ROOT / "data/export/player_games.csv"
    if not path.exists():
        print("  long_tail пропущен: нет data/export/player_games.csv")
        return
    plays: Counter[str] = Counter()
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["app_id"]:
                plays[row["app_id"]] += 1
    counts = np.sort(np.fromiter(plays.values(), dtype=np.int64))[::-1]
    share_games = np.arange(1, len(counts) + 1) / len(counts) * 100
    share_plays = np.cumsum(counts) / counts.sum() * 100

    fig, ax = plt.subplots(figsize=SIZE)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.86, bottom=0.17)
    ax.plot([0, 100], [0, 100], color=FAINT, lw=2, ls=(0, (4, 4)))
    ax.text(62, 55, "если бы все игры\nиграли одинаково", color=MUTED, fontsize=14, rotation=0)
    ax.plot(share_games, share_plays, color=MODEL, lw=3.5)
    for target in (50, 80):
        i = int(np.searchsorted(share_plays, target))
        x, n = share_games[i], i + 1
        ax.plot([x], [target], "o", ms=11, color=MODEL, mec="white", mew=2.5, zorder=5)
        ax.text(x + 2.5, target - 2, f"{target}% всех сыгрываний —\n{n:,} игр ({x:.0f}% каталога)".replace(",", " "),
                fontsize=15, va="top")  # fmt: skip
    ax.set_xlim(0, 100)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    pct_axis(ax)
    ax.set_xlabel("доля игр, от самых популярных к редким")
    ax.set_ylabel("доля всех сыгрываний")
    ax.set_title("Сыгрывания по играм Яндекс Игр")
    total = sum(plays.values())
    games = f"{len(plays):,}".replace(",", " ")
    save(fig, out, "1_long_tail",
         f"{games} игр, {total / 1e6:.1f} млн пар «игрок — игра», 119 тыс. игроков; данные собраны 8 декабря 2026"
         .replace(".", ",", 1))  # fmt: skip


# --- 2. Модель: схема ------------------------------------------------------------------------------------------------
def pipeline(out: Path) -> None:
    fig, ax = plt.subplots(figsize=SIZE)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
    ax.axis("off")
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 6.75)
    steps = [
        ("Ответы", "жанры\nна старте,\n«интересно»,\n«неинтересно»"),
        ("Профиль", "точка вкуса:\n384 числа\nпо описаниям\nи историям"),
        ("Кандидаты", "формула\n+ SASRec:\n300 игр\nиз 19 548"),
        ("Реранкер", "LightGBM,\n26 признаков"),
        ("Качество", "оценки\nигроков,\nбез клонов\nподряд"),
        ("Карточка", "и объяснение:\nпочему она,\nместо\nдо ответа"),
    ]
    w, gap, y0, h = 1.8, 0.2, 2.55, 2.9
    x0 = (12 - (len(steps) * w + (len(steps) - 1) * gap)) / 2
    for k, (head, body) in enumerate(steps):
        x = x0 + k * (w + gap)
        fc = "#f2f2f2" if k == 0 else ("#e3f5ef" if k == len(steps) - 1 else TINT)
        ax.add_patch(FancyBboxPatch((x, y0), w, h, boxstyle="round,pad=0.05,rounding_size=0.15", fc=fc,
                                    ec=MODEL if 0 < k < len(steps) - 1 else FAINT, lw=1.6))  # fmt: skip
        ax.text(x + w / 2, y0 + h - 0.3, head, ha="center", va="top", fontsize=16.5, fontweight="bold")
        ax.text(x + w / 2, y0 + 1.3, body, ha="center", va="center", fontsize=13.5, color=TEXT, linespacing=1.3)
        if k < len(steps) - 1:
            ax.add_patch(FancyArrowPatch((x + w + 0.03, y0 + h / 2), (x + w + gap - 0.03, y0 + h / 2),
                                         arrowstyle="-|>", mutation_scale=18, color=MODEL, lw=1.6))  # fmt: skip
    first_mid, last_mid = x0 + w / 2, x0 + (len(steps) - 1) * (w + gap) + w / 2
    ax.annotate("", xy=(first_mid, y0 - 0.1), xytext=(last_mid, y0 - 0.1),
                arrowprops=dict(arrowstyle="-|>", color=POPULAR, lw=2.2, mutation_scale=20,
                                connectionstyle="arc3,rad=-0.18"))  # fmt: skip
    ax.text(6, 1.05, "ответ на карточку добавляется к ответам — и всё считается заново", ha="center",
            fontsize=15.5, color=TEXT)  # fmt: skip
    ax.text(6, 6.2, "Путь одной карточки", ha="center", fontsize=22, fontweight="bold")
    ax.text(6, 5.75, "всё правее «Ответов» — около 9 мс на ноутбуке, без видеокарты", ha="center", fontsize=15,
            color=MUTED)  # fmt: skip
    save(fig, out, "2_pipeline")


# --- 3. Пример «поднялась после ответа» -------------------------------------------------------------------------------
def rank_change(out: Path, artifacts: Path) -> None:
    from recommender import Recommender

    rec = Recommender.load(artifacts)
    answered, genres, n = 274415, ["race"], 6  # «Смертельный Спуск!», профиль «гонки» из docs/check-scenario.md

    def ranking(liked: list[int], shown: list[int]) -> list[int]:
        s, _ = rec._personal(liked, [], genres, shown)
        sel = rec.selection_scores(s, shown)  # то же, по чему считает место панель стенда (selection_rank)
        order = np.argsort(-np.where(np.isfinite(sel), sel, -np.inf))
        return [int(rec.games[i]["app_id"]) for i in order[:40]]

    before = ranking([], [])  # выдача, из которой выбрали карточку 1
    after = ranking([answered], [answered])  # после «интересно» на карточку 1
    title = {g["app_id"]: g["title"] for g in rec.games}
    star = after[0]

    fig, ax = plt.subplots(figsize=SIZE)
    fig.subplots_adjust(left=0.02, right=0.98, top=0.83, bottom=0.12)
    ax.axis("off")
    ax.set_xlim(0, 12)
    ax.set_ylim(n + 1.2, 0.2)
    xl, xr = 4.3, 7.7
    below = n + 0.8

    def y_of(lst: list[int], app: int) -> float:
        return lst.index(app) + 1 if app in lst[:n] else below

    games = list(dict.fromkeys(before[:n] + after[:n]))
    for app in sorted(games, key=lambda a: a == star):
        yl, yr = y_of(before, app), y_of(after, app)
        hot = app == star
        if app == answered:
            ax.plot([xl, xl + 0.6], [yl, yl], color=MUTED, lw=2, ls=(0, (2, 3)))
            ax.text(xl - 0.25, yl + 0.38, "показали, ответ «интересно»", ha="right", va="center", fontsize=13,
                    color=MUTED)  # fmt: skip
        else:
            ax.plot([xl, xr], [yl, yr], color=MODEL if hot else FAINT, lw=5 if hot else 2, solid_capstyle="round",
                    zorder=3 if hot else 1)  # fmt: skip
        for x, y, side in ((xl, yl, "left"), (xr, yr, "right")):
            if y == below or (app == answered and side == "right"):
                continue
            ax.plot([x], [y], "o", ms=13 if hot else 10, color=MODEL if hot else "white",
                    mec=MODEL if hot else MUTED, mew=2, zorder=4)  # fmt: skip
            rank = int(y)
            label = f"{rank}. {title[app]}" if side == "left" else f"{title[app]}  {rank}."
            ink = TEXT if hot or app == answered else MUTED
            ax.text(x - 0.25 if side == "left" else x + 0.25, y, label, ha="right" if side == "left" else "left",
                    va="center", fontsize=15, fontweight="bold" if hot else "normal", color=ink)  # fmt: skip
    ax.text(xl, 0.35, "до ответа", ha="center", fontsize=16, fontweight="bold")
    ax.text(xr, 0.35, "после ответа", ha="center", fontsize=16, fontweight="bold")
    ax.text((xl + xr) / 2, below + 0.25, f"ниже {n}-го места", ha="center", fontsize=13, color=MUTED)
    fig.text(0.012, 0.95, "Места игр в выдаче до и после одного ответа", fontsize=20, fontweight="bold")
    fig.text(0.012, 0.895, f"Профиль «гонки», «интересно» на «{title[answered]}». «{title[star].split(':')[0]}»: "
             f"{before.index(star) + 1} → 1", fontsize=16, color=MUTED)  # fmt: skip
    save(
        fig,
        out,
        "3_rank_change",
        f"Модель {rec.meta.get('built_at', '')}; место — с учётом штрафа за однообразие, как в «Почему эта игра»",
    )


# --- 4. Precision@5 по протоколу ТЗ -----------------------------------------------------------------------------------
def precision5(out: Path) -> None:
    res = json.loads((ROOT / "docs/data/precision5/results.json").read_text(encoding="utf-8"))
    short = {"puzzles": "Головоломки", "race": "Гонки", "action": "Боевики", "for_girls": "Для девочек",
             "horrors": "Хорроры"}  # fmt: skip
    groups = [short[p["profile"]] for p in res["profiles"]] + ["Среднее"]
    series = [("model", "Итоговая модель", MODEL), ("catalog", "Порядок каталога", CATALOG),
              ("popularity", "Популярность", POPULAR)]  # fmt: skip
    vals = {key: [p[key] * 100 for p in res["profiles"]] + [res["mean"][key] * 100] for key, _, _ in series}

    fig, ax = plt.subplots(figsize=SIZE)
    fig.subplots_adjust(left=0.07, right=0.98, top=0.78, bottom=0.17)
    x = np.arange(len(groups), dtype=float)
    x[-1] += 0.45  # «Среднее» чуть отдельно
    bw = 0.25
    for j, (key, label, color) in enumerate(series):
        xs = x + (j - 1) * (bw + 0.02)
        ax.bar(xs, vals[key], bw, color=color, label=label, zorder=2)
        for xi, v, is_mean in zip(xs, vals[key], [False] * (len(groups) - 1) + [True], strict=True):
            if is_mean or v == 0:
                ax.text(xi, v + 1.5, f"{v:.0f}%", ha="center", va="bottom", fontsize=15 if is_mean else 12.5,
                        fontweight="bold" if is_mean else "normal", color=TEXT if is_mean else MUTED)  # fmt: skip
    ax.axvline((x[-2] + x[-1]) / 2, color=GRID, lw=1.5)
    ax.set_xticks(x, groups)
    ax.get_xticklabels()[-1].set_fontweight("bold")
    pct_axis(ax, 110)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    fig.text(0.012, 0.93, "Precision@5 по протоколу ТЗ на тестовых профилях", fontsize=20, fontweight="bold")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.03), ncol=3, fontsize=15, handlelength=1.2)
    p50 = Decimal(str(res["latency_ms"]["p50"])).quantize(Decimal("0.1"), ROUND_HALF_UP)
    save(fig, out, "4_precision5",
         f"Проверочный набор — 300 игр, общий для всех, K = 5; время выдачи p50 {str(p50).replace('.', ',')} мс; "
         "команда: python -m recommender precision5")  # fmt: skip


# --- 5. Офлайн на реальных игроках ------------------------------------------------------------------------------------
# Таблица итоговой модели из docs/model.pdf, раздел 6 (собирается analysis/model_report.py из data/eval/*).
OFFLINE = [
    ("HR@10", "есть ли в топ-10 игра,\nв которую игрок потом сыграл", 82.5, 58.2, "%"),
    ("HR@10 в хвосте", "то же без 200 самых\nпопулярных игр", 64.5, 16.4, "%"),
    ("«Интересно» из 60", "карточек за сессию,\nимитация на 500 игроках", 6.98, 4.78, ""),
]


def offline(out: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=SIZE)
    fig.subplots_adjust(left=0.04, right=0.96, top=0.7, bottom=0.12, wspace=0.35)
    for ax, (name, sub, ours, base, unit) in zip(axes, OFFLINE, strict=True):
        ax.bar([0, 1], [ours, base], 0.62, color=[MODEL, POPULAR], zorder=2)
        top = 100 if unit == "%" else 8
        for xi, v in ((0, ours), (1, base)):
            txt = f"{v:.1f}%".replace(".", ",") if unit else f"{v:.2f}".replace(".", ",")
            ax.text(xi, v + top * 0.02, txt, ha="center", va="bottom", fontsize=19, fontweight="bold")
        ax.set_ylim(0, top * 1.12)
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
        ax.grid(False)
        ax.set_xticks([0, 1], ["модель", "популярное"])
        ax.set_title(name, fontsize=18.5, loc="center", pad=62)
        ax.text(0.5, 1.04, sub, transform=ax.transAxes, ha="center", va="bottom", fontsize=13.5, color=MUTED)
    fig.text(0.012, 0.93, "Итоговая модель и список популярного на 2 000 отложенных игроках", fontsize=20,
             fontweight="bold")  # fmt: skip
    save(fig, out, "5_offline", "Модель не видела этих игроков при обучении; подробно — docs/model.pdf, раздел 6")


# --- 6. Живые сессии --------------------------------------------------------------------------------------------------
def adaptivity(out: Path) -> None:
    data = json.loads((ROOT / "docs/data/adaptivity_sessions.json").read_text(encoding="utf-8"))
    buckets = [(1, 5), (6, 10), (11, 15), (16, 20)]
    labels = [f"{a}–{b}" for a, b in buckets]

    def share(sessions: list[dict], mode: str) -> list[float]:
        res = []
        for a, b in buckets:
            cards = [c for s in sessions for c in s[mode] if a <= c["position"] <= b]
            res.append(100 * sum(c["match"] >= 1 for c in cards) / len(cards))
        return res

    panels = [("Все 15 сессий", data["sessions"]),
              ("9 стартов без жанров", [s for s in data["sessions"] if s["group"] == "cold"])]  # fmt: skip
    fig, axes = plt.subplots(1, 2, figsize=SIZE, sharey=True)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.78, bottom=0.17, wspace=0.12)
    for ax, (name, sessions) in zip(axes, panels, strict=True):
        for mode, label, color in (("personal", "наша модель", MODEL), ("base", "популярное", POPULAR)):
            ys = share(sessions, mode)
            ax.plot(labels, ys, color=color, lw=3, marker="o", ms=10, mec="white", mew=2, zorder=3)
            ax.text(3.15, ys[-1], f"{label}\n{ys[-1]:.0f}%", color=TEXT, fontsize=14.5, va="center")
        ax.set_title(name, fontsize=17.5)
        ax.set_xlabel("номер карточки в сессии")
        ax.set_xlim(-0.25, 4.35)
        ax.set_xticks(range(4), labels)
        pct_axis(ax, 80)
    axes[0].set_ylabel("карточки по вкусу персоны")
    fig.text(0.012, 0.93, "Доля карточек по вкусу персоны по ходу сессии, 20 карточек на сессию", fontsize=20,
             fontweight="bold")  # fmt: skip
    save(fig, out, "6_adaptivity",
         "Живой стенд, модель model-2026-12-12; ответы даёт LLM-агент с заданным вкусом; "
         "подробно — docs/adaptivity.pdf")  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--artifacts", type=Path, default=ROOT / "data/release/model")
    parser.add_argument("--out", type=Path, default=ROOT / "docs/pitch")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"Графики → {args.out}")
    long_tail(args.out)
    pipeline(args.out)
    rank_change(args.out, args.artifacts)
    precision5(args.out)
    offline(args.out)
    adaptivity(args.out)


if __name__ == "__main__":
    main()
