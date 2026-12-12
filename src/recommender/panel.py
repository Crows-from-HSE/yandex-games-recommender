"""Данные боковой панели (#43): профиль игрока в векторах и объяснение выбора карточки.

Форма ответов — схемы Profile, Explanation и GameMap из docs/openapi.yaml. Объяснение собирается из того
же прохода по кандидатам, что и выбор (Recommender._choose), поэтому совпадает с тем, почему карточку
на самом деле показали.

Основание выбора (basis), правило в docs/dataset.md:
- popular — без жанров и «интересно» (и всегда в режиме без модели, если жанров нет);
- genres — до первого «интересно», если выбраны жанры (и режим без модели с жанрами);
- после первого «интересно» — группа с наибольшим вкладом: история (SASRec) → history, похожесть
  на понравившиеся и формула → preferences, поправка на качество → quality.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from .data import COLLECTIONS
from .rerank import FEATURES

if TYPE_CHECKING:
    from .model import Choice, Recommender

SIMILAR_MAX = 3  # «похожа на» — не больше трёх понравившихся
CLOSEST_MAX = 10
REASONS_MAX = 6
SEQUENCE_INPUT_MAX = 5

# Признак реранкера → русское название и группа вклада (группы — как в схеме Explanation.reasons).
FEATURE_INFO: dict[str, tuple[str, str]] = {
    "formula": ("формула: близость к профилю и популярность", "formula"),
    "formula_rank": ("место по формуле", "formula"),
    "cf_like_mean": ("средняя похожесть на «интересно» (истории игроков)", "liked"),
    "cf_like_max": ("макс. похожесть на «интересно» (истории игроков)", "liked"),
    "cf_dis_mean": ("средняя похожесть на «неинтересно» (истории игроков)", "disliked"),
    "cf_dis_max": ("макс. похожесть на «неинтересно» (истории игроков)", "disliked"),
    "ct_like_mean": ("средняя похожесть на «интересно» (описание)", "liked"),
    "ct_like_max": ("макс. похожесть на «интересно» (описание)", "liked"),
    "ct_dis_mean": ("средняя похожесть на «неинтересно» (описание)", "disliked"),
    "ct_dis_max": ("макс. похожесть на «неинтересно» (описание)", "disliked"),
    "seed_sim": ("близость к выбранным жанрам", "genres"),
    "in_genres": ("игра из выбранных жанров", "genres"),
    "liked_genre_share": ("доля «интересно» с общим жанром", "liked"),
    "pop": ("популярность", "game"),
    "rating": ("рейтинг", "game"),
    "log_rating_count": ("число оценок", "game"),
    "age_days": ("возраст игры", "game"),
    "has_cf": ("есть история игроков", "game"),
    "n_liked": ("сколько «интересно»", "session"),
    "n_disliked": ("сколько «неинтересно»", "session"),
    "step": ("номер карточки в сессии", "session"),
    "recent_max_sim": ("похожесть на недавно показанные", "session"),
    "same_dev_last": ("тот же разработчик, что у прошлой карточки", "session"),
    "item_female_share": ("доля девушек среди игроков", "game"),
    "seq_score": ("SASRec: что играют после понравившихся", "sequence"),
    "seq_rank": ("место у SASRec", "sequence"),
}
assert set(FEATURE_INFO) == set(FEATURES), "у каждого признака реранкера должно быть название"


def _r(x: float, digits: int = 4) -> float:
    return round(float(x), digits)


def _unit(v: np.ndarray) -> np.ndarray | None:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-9 else None


# --- кеш по каталогу: считается один раз на модель ---------------------------------------------------------


def _catalog(rec: Recommender) -> dict:
    cache = rec.__dict__.get("_panel_cache")
    if cache is not None:
        return cache
    mean = rec.vectors.mean(axis=0)
    centroids = {}
    for g in rec.genres:
        rows = rec.genre_rows([g["name"]])
        if len(rows):
            centroids[g["name"]] = _unit(rec.vectors[rows].mean(axis=0) - mean)
    cache = {
        "mean": mean,
        "content_mean": rec.content_part.mean(axis=0),
        "centroids": centroids,
        "xy": None if rec.map_components is None else (rec.vectors - rec.map_mean) @ rec.map_components.T,
        "genre_sets": {g["name"]: frozenset(rec.genre_rows([g["name"]]).tolist()) for g in rec.genres},
    }
    rec.__dict__["_panel_cache"] = cache
    return cache


def _coords(values: np.ndarray) -> dict:
    """x, y и, если карта трёхмерная (#57), z."""
    out = {"x": _r(values[0]), "y": _r(values[1])}
    if len(values) > 2:
        out["z"] = _r(values[2])
    return out


def _point(rec: Recommender, row: int) -> dict:
    xy = _catalog(rec)["xy"]
    g = rec.games[row]
    return {"app_id": g["app_id"], "title": g["title"], **_coords(xy[row])}


def _genre_title(rec: Recommender, name: str) -> str:
    return rec._genre_title.get(name, name)


def _content(rec: Recommender, v: np.ndarray) -> np.ndarray:
    """Контентная половина вектора в масштабе контентных векторов (как Recommender.content_part)."""
    dims = rec.meta.get("dims", {})
    dc, dcf = dims.get("content", 0), dims.get("cf", 0)
    if dc and dcf and dc + dcf == len(v):
        return v[:dc] * np.float32(np.sqrt(2))
    return v


# --- профиль ----------------------------------------------------------------------------------------------


def _stage(liked: list[int], genres: list[str], personal: bool) -> str:
    if personal and liked:
        return "personal"
    return "genres" if genres else "popular"


def profile_view(
    rec: Recommender,
    liked: list[int],
    disliked: list[int],
    genres: list[str],
    shown: list[int],
    personal: bool = True,
    include_vector: bool = False,
) -> dict:
    from .model import profile_vector

    cat = _catalog(rec)
    lr, dr = rec.rows(liked), rec.rows(disliked)
    stage = _stage(lr, genres, personal)
    raw = profile_vector(rec.vectors, lr, dr, rec.genre_seed(genres))
    unit = _unit(raw)

    centered = None if unit is None else _unit(unit - cat["mean"])
    genre_rows = cat["genre_sets"]
    affinity = []
    for g in rec.genres:
        c = cat["centroids"].get(g["name"])
        value = 0.0 if centered is None or c is None else float(np.clip(centered @ c, -1, 1))
        rows = genre_rows[g["name"]]
        affinity.append(
            {
                "name": g["name"],
                "title": g["title"],
                "affinity": _r(value, 3),
                "liked": sum(r in rows for r in lr),
                "disliked": sum(r in rows for r in dr),
            }
        )
    affinity.sort(key=lambda a: -a["affinity"])

    keywords = None
    if rec.keywords is not None:
        keywords = [] if unit is None else rec.keywords.top(_content(rec, unit), cat["content_mean"])

    seen = set(rec.rows([*shown, *liked, *disliked]))
    closest = []
    if unit is not None:
        sims = rec.vectors @ unit
        if seen:
            sims[list(seen)] = -np.inf
        for i in np.argsort(-sims)[: CLOSEST_MAX + len(seen)]:
            if np.isfinite(sims[i]) and len(closest) < CLOSEST_MAX:
                closest.append(
                    {"app_id": rec.games[i]["app_id"], "title": rec.games[i]["title"], "similarity": _r(sims[i], 3)}
                )
        for c in closest:
            c["via"] = "hybrid"

    has_map = cat["xy"] is not None
    point = None
    if has_map and unit is not None and stage != "popular":
        point = _coords((unit - rec.map_mean) @ rec.map_components.T)
    view = {
        "stage": stage,
        "liked_count": len(lr),
        "disliked_count": len(dr),
        "shown_count": len(rec.rows(shown)),
        "genres": affinity,
        "keywords": keywords,
        "closest_games": closest,
        "map": {
            "profile": point,
            "liked": [_point(rec, r) for r in lr] if has_map else [],
            "disliked": [_point(rec, r) for r in dr] if has_map else [],
        },
    }
    dims = rec.meta.get("dims", {})
    if include_vector and dims.get("content") and dims.get("cf"):
        dc = dims["content"]
        view["vector"] = {
            "content": [_r(v, 5) for v in raw[:dc]],
            "cf": [_r(v, 5) for v in raw[dc:]],
            "norm": _r(np.linalg.norm(raw)),
        }
    return view


def game_map(rec: Recommender, sample: int | None = None, seed: int = 0) -> list[dict]:
    xy = _catalog(rec)["xy"]
    if xy is None:
        return []
    rows = np.arange(len(rec.games))
    if sample is not None and sample < len(rows):
        rows = np.sort(np.random.default_rng(seed).choice(rows, sample, replace=False))
    points = []
    for i in rows:
        names = [n for n in rec.games[i]["genre_names"] if n not in COLLECTIONS]
        point = {"app_id": rec.games[i]["app_id"], **_coords(xy[i])}
        if names:
            point["genre"] = names[0]
        points.append(point)
    return points


# --- объяснение -------------------------------------------------------------------------------------------


def _similar(rec: Recommender, row: int, liked_rows: list[int]) -> list[dict]:
    from .model import EXPLAIN_MIN_SIM

    if not liked_rows:
        return []
    hybrid = rec.vectors[liked_rows] @ rec.vectors[row]
    content = rec.content_part[liked_rows] @ rec.content_part[row]
    cf = rec.cf_part[liked_rows] @ rec.cf_part[row]
    out = []
    for j in np.argsort(-hybrid):
        if hybrid[j] < EXPLAIN_MIN_SIM or len(out) == SIMILAR_MAX:
            break
        via = "hybrid" if min(content[j], cf[j]) >= EXPLAIN_MIN_SIM else ("content" if content[j] >= cf[j] else "cf")
        g = rec.games[liked_rows[j]]
        out.append({"app_id": g["app_id"], "title": g["title"], "similarity": _r(hybrid[j], 3), "via": via})
    return out


def _reasons(rec: Recommender, choice: Choice, j: int) -> tuple[list[dict], dict[str, float]]:
    """Вклады признаков в скор реранкера (LightGBM pred_contrib) и их суммы по группам."""
    contrib = rec.ranker.booster.predict(choice.x[j : j + 1], pred_contrib=True, num_threads=1)[0][:-1]
    groups: dict[str, float] = {}
    for name, c in zip(FEATURES, contrib, strict=True):
        group = FEATURE_INFO[name][1]
        groups[group] = groups.get(group, 0.0) + float(c)
    order = np.argsort(-np.abs(contrib))[:REASONS_MAX]
    reasons = [
        {
            "feature": FEATURES[k],
            "title": FEATURE_INFO[FEATURES[k]][0],
            "group": FEATURE_INFO[FEATURES[k]][1],
            "contribution": _r(contrib[k]),
        }
        for k in order
        if abs(contrib[k]) > 1e-6
    ]
    return reasons, groups


def _formula_reasons(choice: Choice, row: int) -> tuple[list[dict], dict[str, float]]:
    """Без реранкера: кандидат отбирается по z(формула) + SEQUENCE_WEIGHT · z(SASRec) — это и есть вклады."""
    from .model import _z

    zf = float(_z(choice.formula)[row])  # как в Recommender.candidates: z по всему каталогу
    reasons = [{"feature": "formula", "title": FEATURE_INFO["formula"][0], "group": "formula", "contribution": _r(zf)}]
    groups = {"formula": zf}
    if choice.ctx is not None and choice.ctx.seq is not None:
        from .model import SEQUENCE_WEIGHT

        zs = SEQUENCE_WEIGHT * float(_z(choice.ctx.seq)[row])
        reasons.append(
            {"feature": "seq_score", "title": FEATURE_INFO["seq_score"][0], "group": "sequence", "contribution": _r(zs)}
        )
        groups["sequence"] = zs
    reasons.sort(key=lambda r: -abs(r["contribution"]))
    return reasons, groups


def _basis(liked_rows: list[int], genres: list[str], personal: bool, groups: dict[str, float], quality: float) -> str:
    if not personal or not liked_rows:
        return "genres" if genres else "popular"
    strength = {
        "preferences": groups.get("liked", 0.0) + groups.get("formula", 0.0),
        "history": groups.get("sequence", 0.0),
        "quality": quality,
    }
    best = max(strength, key=strength.get)
    return best if strength[best] > 0 else "preferences"


def _summary(
    rec: Recommender,
    basis: str,
    row: int,
    similar: list[dict],
    genre: str | None,
    personal: bool,
    last_liked: int | None,
) -> str:
    g = rec.games[row]
    if basis == "preferences":
        return f"Похожа на понравившуюся «{similar[0]['title']}»" if similar else "Лежит рядом с вашим профилем"
    if basis == "history" and last_liked is not None:
        return f"После «{rec.games[last_liked]['title']}» игроки часто идут в эту игру"
    if basis == "quality":
        rating = g.get("rating")
        return f"Высокие оценки игроков: {rating:.1f} ★".replace(".", ",") if rating else "Хорошие оценки игроков"
    if basis == "genres" and genre:
        return f"Из выбранного жанра «{_genre_title(rec, genre)}»"
    return "Одна из самых популярных игр" if personal else "Популярное: режим без нашей модели"


def _rotation_genre(
    rec: Recommender, row: int, liked: list[int], disliked: list[int], genres: list[str], shown: list[int]
) -> str | None:
    """Жанр, из которого взята карточка до первого «интересно»: очередь жанров или первый подходящий."""
    if not genres:
        return None
    seen = {*rec.rows(shown), *rec.rows(liked), *rec.rows(disliked)}
    if rec.rotate_genres and len(genres) > 1 and not rec.rows(liked):
        return genres[len(seen) % len(genres)]
    own = set(rec.games[row]["genre_names"])
    return next((name for name in genres if name in own), genres[0])


def _rank(scores: np.ndarray, row: int) -> int | None:
    if not np.isfinite(scores[row]):
        return None
    return int((scores > scores[row]).sum()) + 1


def _previous_rank(
    rec: Recommender,
    row: int,
    liked: list[int],
    disliked: list[int],
    genres: list[str],
    shown: list[int],
    personal: bool,
) -> dict | None:
    """Место карточки до последнего ответа: тот же расчёт без него. None на первой карточке."""
    answered = set(liked) | set(disliked)
    last = next((a for a in reversed(shown) if a in answered), None)
    if last is None:
        return None
    prev_liked = [a for a in liked if a != last]
    prev_disliked = [a for a in disliked if a != last]
    prev_shown = [a for a in shown if a != last]
    if personal:
        before = rec.selection_rank(prev_liked, prev_disliked, genres, prev_shown, row)
    else:
        base = rec.scores(prev_liked, prev_disliked, genres, personal=False)
        base[rec.rows([*prev_shown, *prev_liked, *prev_disliked])] = -np.inf
        before = _rank(base, row)
    lr = rec.row.get(last)
    return {
        "before": before,
        "answer": {
            "app_id": last,
            "title": rec.games[lr]["title"] if lr is not None else "",
            "answer": "interesting" if last in set(liked) else "not_interesting",
        },
    }


def explain(
    rec: Recommender,
    choice: Choice,
    liked: list[int],
    disliked: list[int],
    genres: list[str],
    shown: list[int],
    personal: bool = True,
    compare_previous: bool = True,
) -> dict:
    row = choice.rows[0]
    g = rec.games[row]
    lr = rec.rows(liked) if personal else []
    similar = _similar(rec, row, lr)

    reasons: list[dict] = []
    groups: dict[str, float] = {}
    quality = 0.0
    scores: dict = {}
    sequence = None
    if personal and choice.cand is not None and len(choice.cand):
        j = int(np.flatnonzero(choice.cand == row)[0])
        unseen = np.isfinite(choice.boosted)
        scores["formula"] = _r(choice.formula[row])
        scores["formula_rank"] = int((choice.formula[unseen] > choice.formula[row]).sum()) + 1
        scores["sequence"] = None if choice.ctx.seq is None else _r(choice.ctx.seq[row])
        scores["candidate_rank"] = j + 1
        scores["candidates"] = len(choice.cand)
        if rec.ranker is not None and choice.x is not None:
            reasons, groups = _reasons(rec, choice, j)
            quality = float(choice.quality[j])
            scores["ranker"] = _r(choice.ranker_raw[j])
        else:
            reasons, groups = _formula_reasons(choice, row)
            scores["ranker"] = None
        scores["quality_bonus"] = _r(quality)
        if choice.ctx.seq is not None and choice.ctx.liked:
            seq_rank = int((choice.ctx.seq > choice.ctx.seq[row]).sum()) + 1
            sequence = {
                "input": [
                    {"app_id": rec.games[r]["app_id"], "title": rec.games[r]["title"]}
                    for r in choice.ctx.liked[-SEQUENCE_INPUT_MAX:]
                ],
                "rank": seq_rank,
            }
    else:
        scores.update(
            {"candidate_rank": _rank(choice.scores, row) or 1, "candidates": int(np.isfinite(choice.scores).sum())}
        )
        scores.update({"sequence": None, "ranker": None, "quality_bonus": 0.0})
    scores["diversity_penalty"] = _r(min(0.0, choice.adjusted[row] - choice.scores[row]))
    scores["final"] = _r(choice.adjusted[row])

    basis = _basis(lr, genres, personal, groups, quality)
    genre = _rotation_genre(rec, row, liked, disliked, genres, shown) if basis == "genres" else None
    summary = _summary(rec, basis, row, similar, genre, personal, lr[-1] if lr else None)

    out = {
        "app_id": g["app_id"],
        "title": g["title"],
        "position": len(rec.rows(shown)) + 1,
        "basis": basis,
        "summary": summary,
        "similar_to": similar,
        "sequence": sequence,
        "scores": scores,
        "reasons": reasons,
        "alternatives": [
            {"app_id": rec.games[r]["app_id"], "title": rec.games[r]["title"], "final": _r(v)}
            for r, v in sorted(choice.first.items(), key=lambda kv: -kv[1])
            if r != row
        ][:3],
    }
    if compare_previous:
        change = _previous_rank(rec, row, liked, disliked, genres, shown, personal)
        if change is not None:
            change["after"] = 1  # показанная карточка — лучшая в той же выдаче со штрафом за однообразие
        out["rank_change"] = change
    return out
