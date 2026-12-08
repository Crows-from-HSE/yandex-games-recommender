"""Представления игр: жанры, контент (описание, жанры, теги) и коллаборативные векторы по историям игроков."""

from __future__ import annotations

import numpy as np
import pandas as pd
import scipy.sparse as sp
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

CONTENT_DIM = 256
CF_DIM = 128
NOISY_TAG_SHARE = 1 / 3  # теги у трети каталога и больше («бесплатные», «без скачивания») — SEO-шум
META_WEIGHT = 1.5  # вес жанров и тегов относительно слов описания
META_DIM = 64  # жанры и теги отдельно, когда текст — эмбеддинги модели


def _svd(m: sp.spmatrix, dim: int) -> TruncatedSVD:
    dim = max(1, min(dim, min(m.shape) - 1))
    return TruncatedSVD(dim, random_state=0).fit(m)


def genre_matrix(games: pd.DataFrame, genres: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    """One-hot жанров, строки нормированы. Возвращает матрицу и имена жанров по столбцам."""
    row = pd.Series(np.arange(len(games)), index=games.app_id)
    names = sorted(genres.name.unique())
    col = {n: i for i, n in enumerate(names)}
    m = sp.csr_matrix(
        (np.ones(len(genres)), (row[genres.app_id].to_numpy(), genres.name.map(col).to_numpy())),
        shape=(len(games), len(names)),
    )
    return normalize(m).toarray(), names


def content_vectors(
    games: pd.DataFrame,
    genres: pd.DataFrame,
    tags: pd.DataFrame,
    dim: int = CONTENT_DIM,
    text_emb: np.ndarray | None = None,
    meta_weight: float = META_WEIGHT,
) -> np.ndarray:
    """Контентные векторы игр: текст (название + описание) плюс жанры и теги.

    Без text_emb текст — TF-IDF, всё вместе сжимается LSA. С text_emb (эмбеддинги предобученной модели,
    строки в порядке games) текст берётся из них, а жанры и теги сжимаются LSA отдельно и приклеиваются.
    """
    useful = tags[tags.games_count <= NOISY_TAG_SHARE * len(games)]
    tag_txt = useful.assign(t=lambda d: "tag_" + d.tag_id.astype(str)).groupby("app_id").t.agg(" ".join)
    genre_txt = genres.assign(t=lambda d: "genre_" + d.name).groupby("app_id").t.agg(" ".join)
    meta = genre_txt.reindex(games.app_id, fill_value="") + " " + tag_txt.reindex(games.app_id, fill_value="")
    meta = meta.to_numpy()
    text = games.title.fillna("") + ". " + games.description.fillna("")

    small = len(games) < 1000  # на маленьком каталоге (тесты) частотные пороги выкинули бы всё
    meta_m = TfidfVectorizer(token_pattern=r"\S+", min_df=1 if small else 2).fit_transform(meta)
    if text_emb is not None:
        meta_dense = normalize(_svd(meta_m, META_DIM).transform(meta_m))
        return normalize(np.hstack([normalize(text_emb), meta_weight * meta_dense]))
    words = TfidfVectorizer(
        min_df=1 if small else 3,
        max_df=1.0 if small else 0.3,
        max_features=60000,
        ngram_range=(1, 2),
        sublinear_tf=True,
    ).fit_transform(text)
    m = normalize(sp.hstack([words, meta_weight * meta_m]).tocsr())
    return normalize(_svd(m, dim).transform(m))


def cf_vectors(plays: pd.DataFrame, games: pd.DataFrame, dim: int = CF_DIM) -> np.ndarray:
    """PureSVD по матрице игрок × игра: игры, в которые играют одни и те же люди, получают близкие векторы.

    У игры без игроков вектор нулевой — её ранжирует контентная часть гибрида.
    """
    row = pd.Series(np.arange(len(games)), index=games.app_id)
    _, users = np.unique(plays.nickname.to_numpy(), return_inverse=True)
    m = sp.csr_matrix((np.ones(len(plays)), (users, row[plays.app_id].to_numpy())), shape=(users.max() + 1, len(games)))
    svd = _svd(normalize(m), dim)  # нормировка строк: длинные истории не перевешивают
    return normalize(svd.components_.T * svd.singular_values_)


def hybrid_vectors(content: np.ndarray, cf: np.ndarray) -> np.ndarray:
    """Склейка с равным весом: скалярное произведение гибридов = среднее двух сходств."""
    return np.hstack([content, cf]) / np.sqrt(2)


FEMALE_PRIOR_PLAYERS = 10  # сглаживание доли девушек у игр с малым числом игроков известного пола


def female_share(plays: pd.DataFrame, games: pd.DataFrame, gender: pd.Series) -> np.ndarray:
    """Доля девушек среди игроков игры с известным полом, сглаженная к общей доле; NaN, если пола нет вовсе."""
    if gender.empty:
        return np.full(len(games), np.nan)
    known = plays.assign(g=plays.nickname.map(gender)).dropna(subset=["g"])
    if known.empty:
        return np.full(len(games), np.nan)
    prior = (known.g == "f").mean()
    stats = known.groupby("app_id").g.agg(f=lambda s: (s == "f").sum(), n="size").reindex(games.app_id, fill_value=0)
    k = FEMALE_PRIOR_PLAYERS
    return ((stats.f + prior * k) / (stats.n + k)).to_numpy()


def popularity(plays: pd.DataFrame, games: pd.DataFrame) -> np.ndarray:
    """log(1 + число игроков), отнормированный в [0, 1]."""
    counts = plays.app_id.value_counts().reindex(games.app_id, fill_value=0).to_numpy(dtype=float)
    log = np.log1p(counts)
    return log / log.max() if log.max() > 0 else log
