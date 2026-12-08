"""Цифры по датасету для docs/dataset.md.

Запуск из корня репо (нужны CSV скрапера в data/export/, около 15 секунд):
    python analysis/eda.py
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data" / "export"
TABLES = [
    "games", "categories", "game_categories", "tags", "game_tags", "player_games", "players",
    "similar_games", "ugc_reviews", "player_reviews",
]  # fmt: skip

QUERIES = {
    "Каталог: заполненность полей": """
        select count(*) games,
               avg((coalesce(length(trim(description)), 0) > 0)::int) description,
               avg((coalesce(length(trim(instruction)), 0) > 0)::int) instruction,
               avg((cover_url is not null)::int) cover,
               avg((rating_count > 0)::int) has_ratings,
               avg(has_purchases) purchases,
               avg(has_leaderboards) leaderboards
        from games where in_catalog = 1""",
    "Каталог: длины текстов и оценки (квантили 5/25/50/75/95%)": """
        select quantile_cont(length(description), [0.05, 0.25, 0.5, 0.75, 0.95]) description_len,
               quantile_cont(rating_count, [0.05, 0.25, 0.5, 0.75, 0.95]) rating_count,
               quantile_cont(rating, [0.05, 0.25, 0.5, 0.75, 0.95]) rating
        from games where in_catalog = 1""",
    "Каталог: возраст и новизна": """
        select age_rating, count(*) games,
               count(*) filter (where first_published >= '2026-01-01') published_2026
        from games where in_catalog = 1 group by 1 order by games desc""",
    "Жанры": """
        select c.title, c.name, count(*) games,
               round(100.0 * count(*) / (select count(*) from games where in_catalog = 1), 1) pct
        from game_categories gc join categories c using (category_id) join games g using (app_id)
        where g.in_catalog = 1 group by all order by games desc""",
    "Жанров у игры": """
        with x as (select g.app_id, count(gc.category_id) k from games g left join game_categories gc using (app_id)
                   where g.in_catalog = 1 group by 1)
        select k genres, count(*) games from x group by 1 order by 1""",
    "Самые частые теги (SEO-шум сверху)": "select title, games_count from tags order by games_count desc limit 15",
    "Клоны: первое слово названия": """
        select regexp_extract(lower(title), '^([a-zа-яё]+)', 1) word, count(*) games
        from games where in_catalog = 1 group by 1 having word <> '' order by games desc limit 10""",
    "Игроки: длина истории (последние 50 игр)": """
        with u as (select nickname, count(*) k from player_games group by 1)
        select count(*) players, quantile_cont(k, [0.1, 0.25, 0.5, 0.75, 0.9]) history,
               count(*) filter (where k >= 20) ge20
        from u""",
    "Игроки: профиль (квантили 10/50/90%)": """
        select quantile_cont(games_played_count, [0.1, 0.5, 0.9]) games_played,
               quantile_cont(total_play_time_minutes / 60, [0.1, 0.5, 0.9]) play_hours,
               quantile_cont(gamer_level, [0.1, 0.5, 0.9]) level
        from players where status = 'ok'""",
    "Игры: покрытие историями игроков": """
        with p as (select app_id, count(*) n from player_games group by 1)
        select (select count(*) from games where in_catalog = 1) catalog,
               count(*) filter (where n >= 1) played_any, count(*) filter (where n >= 10) played_ge10,
               quantile_cont(n, [0.5, 0.9, 0.99]) plays
        from p join games g using (app_id) where g.in_catalog = 1""",
    "Игры: концентрация (сколько игр дают долю всех сыгрываний)": """
        with p as (select app_id, count(*) n from player_games group by 1),
             r as (select sum(n) over (order by n desc) cs, sum(n) over () tot,
                          row_number() over (order by n desc) rk from p)
        select max(rk) filter (where cs <= 0.5 * tot) top_for_50pct,
               max(rk) filter (where cs <= 0.8 * tot) top_for_80pct
        from r""",
    "Отзывы: распределение оценок": """
        select rating, count(*) reviews, round(100.0 * count(*) / sum(count(*)) over (), 1) pct
        from ugc_reviews group by 1 order by 1""",
    "Отзывы: авторов и отзывов на автора": """
        with a as (select author_id, count(*) k from ugc_reviews where author_id is not null group by 1)
        select count(*) authors, quantile_cont(k, [0.5, 0.9, 0.99]) per_author,
               count(*) filter (where k >= 5) ge5, count(*) filter (where k >= 10) ge10
        from a""",
    "Похожие игры Яндекса": """
        with s as (select similar_app_id, count(*) n from similar_games group by 1)
        select (select count(distinct app_id) from similar_games) sources,
               count(*) distinct_targets, quantile_cont(n, [0.5, 0.9, 0.99]) in_degree,
               (select count(*) from games where in_catalog = 1
                and app_id not in (select similar_app_id from similar_games)) never_recommended
        from s""",
    "Похожие игры Яндекса: доля пар с общим жанром": """
        with gg as (select app_id, list(category_id) cats from game_categories group by 1)
        select avg((len(list_intersect(a.cats, b.cats)) > 0)::int) same_genre
        from similar_games s join gg a on a.app_id = s.app_id join gg b on b.app_id = s.similar_app_id""",
    "Смещение выборки игроков: доля игр с лидербордами": """
        select (select avg(has_leaderboards) from games where in_catalog = 1) in_catalog,
               (select avg(g.has_leaderboards) from player_games p join games g using (app_id)) in_histories""",
}


def main() -> None:
    con = duckdb.connect()
    for t in TABLES:
        csv = DATA / f"{t}.csv"
        con.execute(f"create view {t} as select * from read_csv_auto('{csv}', header = true, sample_size = -1)")
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    for title, sql in QUERIES.items():
        print(f"\n## {title}")
        print(con.execute(sql).df().to_string(index=False))


if __name__ == "__main__":
    main()
