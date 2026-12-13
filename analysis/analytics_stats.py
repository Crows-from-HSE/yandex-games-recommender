# ruff: noqa: E501
"""Статистика сигналов пользователей для единого аналитического отчёта (docs/analytics.pdf).

Считает по сырой выгрузке скрапера (data/eda.duckdb) и векторам релизной модели и сохраняет всё в
docs/data/analytics_stats.json — отчёт собирается из этого файла и без 2 ГБ сырых данных.

    uv run --with duckdb python analysis/analytics_stats.py [--artifacts data/release/model]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/data/analytics_stats.json"
SEED = 0


def q(con, sql: str) -> pd.DataFrame:
    return con.execute(sql).df()


def quant(s: pd.Series) -> dict:
    s = s.dropna()
    return {"n": int(len(s)), "mean": float(s.mean()), "p10": float(s.quantile(0.1)), "p25": float(s.quantile(0.25)),
            "median": float(s.median()), "p75": float(s.quantile(0.75)), "p90": float(s.quantile(0.9)),
            "max": float(s.max())}  # fmt: skip


def spearman(df: pd.DataFrame) -> dict:
    c = df.rank().corr()
    return {"vars": list(c.columns), "matrix": c.round(3).values.tolist(), "n": int(len(df))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=ROOT / "data/eda.duckdb")
    ap.add_argument("--artifacts", type=Path, default=ROOT / "data/release/model")
    args = ap.parse_args()
    con = duckdb.connect(str(args.db), read_only=True)
    st: dict = {}

    # --- 1. Обзор сигналов -----------------------------------------------------------------------------------------
    cat = "(select app_id from games where in_catalog)"
    st["catalog_games"] = int(con.execute("select count(*) from games where in_catalog").fetchone()[0])
    overview = []
    for name, sql_users, sql_events, sql_games in [
        ("played", "select count(distinct nickname) from player_games", "select count(*) from player_games",
         f"select count(distinct app_id) from player_games where app_id in {cat}"),
        ("ugc_rating", "select count(distinct author_id) from ugc_reviews", "select count(*) from ugc_reviews",
         f"select count(distinct app_id) from ugc_reviews where app_id in {cat}"),
        ("player_review", "select count(distinct nickname) from player_reviews", "select count(*) from player_reviews",
         f"select count(distinct app_id) from player_reviews where app_id in {cat}"),
        ("leaderboard", "select count(distinct nickname) from leaderboard_entries",
         "select count(*) from leaderboard_entries",
         f"select count(distinct app_id) from leaderboard_entries where app_id in {cat}"),
        ("similar", "select 0", "select count(*) from similar_games",
         f"select count(distinct app_id) from similar_games where app_id in {cat}"),
    ]:  # fmt: skip
        overview.append({"signal": name, "users": int(con.execute(sql_users).fetchone()[0]),
                         "events": int(con.execute(sql_events).fetchone()[0]),
                         "games": int(con.execute(sql_games).fetchone()[0])})  # fmt: skip
    st["overview"] = overview

    # --- 2. Распределения ------------------------------------------------------------------------------------------
    per_player = q(con, "select nickname, count(*) n from player_games group by 1")
    st["history_len"] = quant(per_player["n"])
    st["history_len_hist"] = np.histogram(per_player["n"], bins=np.arange(0, 52, 2))[0].tolist()
    per_author = q(con, "select author_id, count(*) n from ugc_reviews group by 1")
    st["reviews_per_author"] = quant(per_author["n"])
    st["reviews_per_author_buckets"] = {
        "1": int((per_author.n == 1).sum()), "2–4": int(per_author.n.between(2, 4).sum()),
        "5–9": int(per_author.n.between(5, 9).sum()), "10+": int((per_author.n >= 10).sum())}  # fmt: skip
    st["ugc_stars"] = q(con, "select rating, count(*) n from ugc_reviews group by 1 order by 1").set_index("rating")[
        "n"].astype(int).to_dict()  # fmt: skip
    st["player_review_stars"] = q(con, "select score, count(*) n from player_reviews group by 1 order by 1").set_index(
        "score")["n"].astype(int).to_dict()  # fmt: skip
    plays = q(con, f"select app_id, count(*) n from player_games where app_id in {cat} group by 1")
    counts = np.sort(plays["n"].to_numpy())[::-1]
    cum = np.cumsum(counts) / counts.sum()
    st["plays_concentration"] = {
        "games_with_plays": int(len(counts)), "pairs": int(counts.sum()),
        "games_for_50": int(np.searchsorted(cum, 0.5) + 1), "games_for_80": int(np.searchsorted(cum, 0.8) + 1),
        "top200_share": float(cum[199]), "top13_share": float(cum[12]),
        "curve": [float(cum[min(len(cum) - 1, int(len(cum) * x / 100))]) for x in range(0, 101)]}  # fmt: skip
    players = q(con, "select * from players where status = 'ok'")
    st["players_ok"] = int(len(players))
    st["players_profile"] = {c: quant(pd.to_numeric(players[c], errors="coerce")) for c in
                             ["games_played_count", "total_play_time_minutes", "gamer_level", "days_on_platform"]}  # fmt: skip

    # --- 3. Связи сигналов на уровне игры --------------------------------------------------------------------------
    g = q(con, """
        with p as (select app_id, count(*) plays from player_games group by 1),
             u as (select app_id, count(*) ugc_n, avg(rating) ugc_mean, avg((rating = 1)::int) ugc_1star,
                          avg((rating = 5)::int) ugc_5star from ugc_reviews group by 1),
             pr as (select app_id, count(*) pr_n, avg(score) pr_mean from player_reviews group by 1),
             lb as (select app_id, count(distinct nickname) lb_players from leaderboard_entries group by 1),
             si as (select similar_app_id app_id, count(*) similar_in from similar_games group by 1),
             fem as (select pg.app_id, avg((pgd.gender = 'f')::int) female_share, count(*) known
                     from player_games pg join read_csv_auto('data/export/player_gender.csv', all_varchar=true) pgd on pgd.nickname = pg.nickname
                     where pgd.gender in ('m', 'f') group by 1)
        select g.app_id, coalesce(p.plays, 0) plays, g.rating_count, nullif(g.rating, 0) rating,
               coalesce(u.ugc_n, 0) ugc_n, u.ugc_mean, u.ugc_1star, u.ugc_5star, coalesce(pr.pr_n, 0) pr_n, pr.pr_mean,
               coalesce(lb.lb_players, 0) lb_players, coalesce(si.similar_in, 0) similar_in,
               length(g.description) desc_len,
               date_diff('day', try_cast(g.first_published as timestamp), timestamp '2026-12-08') age_days,
               case when fem.known >= 30 then fem.female_share end female_share
        from games g left join p using (app_id) left join u using (app_id) left join pr using (app_id)
             left join lb using (app_id) left join si using (app_id) left join fem using (app_id)
        where g.in_catalog
    """)  # fmt: skip
    cols = ["plays", "rating_count", "rating", "ugc_n", "ugc_mean", "ugc_1star", "pr_mean", "lb_players",
            "similar_in", "desc_len", "age_days", "female_share"]  # fmt: skip
    st["game_corr"] = spearman(g[cols])
    st["game_corr_pairs_n"] = {c: int(g[c].notna().sum()) for c in cols}
    # популярность против качества: средняя оценка по децилям популярности
    gg = g[g.plays > 0].copy()
    gg["decile"] = pd.qcut(gg.plays.rank(method="first"), 10, labels=False) + 1
    st["quality_by_pop_decile"] = (
        gg.groupby("decile").agg(plays=("plays", "median"), ugc_mean=("ugc_mean", "mean"), rating=("rating", "mean"))
        .reset_index().round(3).to_dict(orient="records"))  # fmt: skip

    # --- 4. Связи на уровне игрока ---------------------------------------------------------------------------------
    pl = q(con, """
        with h as (select nickname, count(*) history from player_games group by 1),
             r as (select nickname, count(*) reviews, avg(score) review_mean from player_reviews group by 1),
             l as (select nickname, count(*) lb_entries from leaderboard_entries group by 1)
        select try_cast(p.games_played_count as double) games_played, try_cast(p.total_play_time_minutes as double) play_minutes,
               try_cast(p.gamer_level as double) level, try_cast(p.days_on_platform as double) platform_days,
               coalesce(h.history, 0) history, coalesce(r.reviews, 0) reviews, r.review_mean, coalesce(l.lb_entries, 0) lb_entries
        from players p left join h using (nickname) left join r using (nickname) left join l using (nickname)
        where p.status = 'ok'
    """)  # fmt: skip
    st["player_corr"] = spearman(
        pl[["games_played", "play_minutes", "level", "platform_days", "history", "reviews", "lb_entries"]]
    )

    # --- 5. Согласованность сигналов -------------------------------------------------------------------------------
    agree = con.execute("""
        select count(*) n, avg((pg.app_id is not null)::int) in_history,
               avg(case when pg.app_id is not null then pr.score end) score_played,
               avg(case when pg.app_id is null then pr.score end) score_not_played,
               avg(case when pg.app_id is not null then (pr.score >= 4)::int end) pos_played,
               avg(case when pg.app_id is null then (pr.score >= 4)::int end) pos_not_played
        from player_reviews pr left join player_games pg on pg.nickname = pr.nickname and pg.app_id = pr.app_id
    """).fetchone()  # fmt: skip
    st["review_vs_played"] = dict(zip(["n", "in_history", "score_played", "score_not_played", "pos_played",
                                       "pos_not_played"], [float(x) for x in agree], strict=True))  # fmt: skip
    st["lb_vs_played"] = float(con.execute("""
        select avg((pg.app_id is not null)::int) from (select distinct nickname, app_id from leaderboard_entries) le
        left join player_games pg on pg.nickname = le.nickname and pg.app_id = le.app_id""").fetchone()[0])  # fmt: skip

    # --- 6. Жанры: совместные игры ---------------------------------------------------------------------------------
    gc = q(con, """select gc.app_id, c.title from game_categories gc join categories c using (category_id)
                   where c.name not in ('popular', 'new', 'for_toddlers', 'casino')""")  # fmt: skip
    top = gc.title.value_counts().head(12).index.tolist()
    pg_gen = q(con, "select nickname, app_id from player_games")
    pg_gen = pg_gen.merge(gc[gc.title.isin(top)], on="app_id")
    player_genre = (pg_gen.groupby(["nickname", "title"]).size() > 0).unstack(fill_value=False)[top]
    pa = player_genre.mean()
    lift = []
    for a in top:
        row = []
        sub = player_genre[player_genre[a]]
        for b in top:
            row.append(round(float(sub[b].mean() / pa[b]), 3) if a != b else None)
        lift.append(row)
    st["genre_lift"] = {"genres": top, "lift": lift, "share_players": pa.round(3).to_dict()}

    # --- 7. Связность истории: подряд сыгранные игры похожи? ------------------------------------------------------
    games = json.loads((args.artifacts / "games.json").read_text(encoding="utf-8"))
    row = {gm["app_id"]: i for i, gm in enumerate(games)}
    vec = np.load(args.artifacts / "vectors.npy").astype(np.float32)
    content = vec[:, :256] * np.sqrt(2)
    content /= np.linalg.norm(content, axis=1, keepdims=True) + 1e-9
    genres = [set(gm["genre_names"]) for gm in games]
    hist = q(con, "select nickname, app_id, last_played_at from player_games order by nickname, last_played_at desc")
    hist = hist[hist.app_id.isin(row)]
    hist["r"] = hist.app_id.map(row)
    rng = np.random.default_rng(SEED)
    a_cons, b_cons, a_same, b_same = [], [], [], []
    for _nick, grp in hist.groupby("nickname", sort=False):
        r = grp["r"].to_numpy()
        if len(r) < 4:
            continue
        a_cons.append(r[:-1])
        b_cons.append(r[1:])
        perm = rng.permutation(len(r))
        a_same.append(r[perm][:-1])
        b_same.append(r[perm][1:])
    a_cons, b_cons = np.concatenate(a_cons), np.concatenate(b_cons)
    a_same, b_same = np.concatenate(a_same), np.concatenate(b_same)
    n = len(a_cons)
    pool = hist["r"].to_numpy()
    a_rand, b_rand = rng.choice(pool, n), rng.choice(pool, n)  # случайные пары с той же популярностью игр

    def pair_stats(a, b):
        idx = rng.choice(len(a), min(len(a), 400_000), replace=False)
        a, b = a[idx], b[idx]
        cos = np.einsum("ij,ij->i", content[a], content[b])
        same_genre = np.fromiter((len(genres[x] & genres[y]) > 0 for x, y in zip(a, b, strict=True)), bool)
        return {"pairs": int(len(a)), "content_cos": float(cos.mean()), "share_genre": float(same_genre.mean()),
                "cos_p75": float(np.quantile(cos, 0.75))}  # fmt: skip

    st["sequence_coherence"] = {"consecutive": pair_stats(a_cons, b_cons), "same_player_shuffled": pair_stats(a_same, b_same),
                                "random_players": pair_stats(a_rand, b_rand)}  # fmt: skip

    # --- 8. «Похожие игры» Яндекса ---------------------------------------------------------------------------------
    sim = q(con, "select app_id, similar_app_id from similar_games")
    sim = sim[sim.app_id.isin(row) & sim.similar_app_id.isin(row)]
    sa, sb = sim.app_id.map(row).to_numpy(), sim.similar_app_id.map(row).to_numpy()
    indeg = sim.similar_app_id.value_counts()
    st["yandex_similar"] = {**pair_stats(sa, sb), "targets": int(sim.similar_app_id.nunique()),
                            "catalog": len(games), "never_recommended": int(len(games) - sim.similar_app_id.nunique()),
                            "max_indegree": int(indeg.max())}  # fmt: skip

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
