"""Представления игр: жанры, контент (описание, жанры, теги) и коллаборативные векторы по историям игроков."""

from __future__ import annotations

import re
from dataclasses import dataclass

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
KEYWORDS_VOCAB = 6000  # слов в словаре «слов вкуса» (#43): самые частые однословные из TF-IDF
_WORD = re.compile(r"^[a-zа-яё]{4,}$")


@dataclass
class Keywords:
    """Обратная проекция LSA на словарь (#43): какие слова описаний стоят за контентным вектором."""

    words: list[str]
    loadings: np.ndarray  # dim × len(words): строки компонент LSA по этим словам

    def top(self, content: np.ndarray, mean: np.ndarray, k: int = 8) -> list[dict]:
        """Слова, к которым тянется контентный вектор сильнее, чем средний по каталогу."""
        w = (content - mean) @ self.loadings.astype(np.float32)
        best = np.argsort(-w)[:k]
        best = best[w[best] > 0]
        if not len(best):
            return []
        return [{"word": self.words[i], "weight": round(float(w[i] / w[best[0]]), 3)} for i in best]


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
    with_keywords: bool = False,
) -> np.ndarray | tuple[np.ndarray, Keywords | None]:
    """Контентные векторы игр: текст (название + описание) плюс жанры и теги.

    Без text_emb текст — TF-IDF, всё вместе сжимается LSA. С text_emb (эмбеддинги предобученной модели,
    строки в порядке games) текст берётся из них, а жанры и теги сжимаются LSA отдельно и приклеиваются.
    with_keywords — вернуть ещё словарь для «слов вкуса» (None, если текст из эмбеддингов: слов там нет).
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
        vectors = normalize(np.hstack([normalize(text_emb), meta_weight * meta_dense]))
        return (vectors, None) if with_keywords else vectors
    vectorizer = TfidfVectorizer(
        min_df=1 if small else 3,
        max_df=1.0 if small else 0.3,
        max_features=60000,
        ngram_range=(1, 2),
        sublinear_tf=True,
    )
    words = vectorizer.fit_transform(text)
    m = normalize(sp.hstack([words, meta_weight * meta_m]).tocsr())
    svd = _svd(m, dim)
    vectors = normalize(svd.transform(m))
    if not with_keywords:
        return vectors
    # словарь — частые однословные термины (меньше idf — чаще); столбцы слов идут первыми в m
    terms = vectorizer.get_feature_names_out()
    cols = [j for j in np.argsort(vectorizer.idf_, kind="stable") if _WORD.match(terms[j])][:KEYWORDS_VOCAB]
    return vectors, Keywords([str(terms[j]) for j in cols], svd.components_[:, cols].astype(np.float16))


MAP_SAMPLE = 8000  # игр для PCA карты: на всём каталоге то же самое, но дольше
MAP_DIMS = 3  # карта в панели трёхмерная, с поворотом (#57)


def map_basis(
    vectors: np.ndarray, sample: int = MAP_SAMPLE, seed: int = 0, dims: int = MAP_DIMS
) -> tuple[np.ndarray, np.ndarray]:
    """Карта игр для панели (#43, #57): среднее и главные компоненты векторов. Похожие игры лежат рядом,
    а профиль проецируется так же, как игра."""
    rows = np.random.default_rng(seed).permutation(len(vectors))[:sample]
    mean = vectors.mean(axis=0)
    _, _, vt = np.linalg.svd(vectors[rows] - mean, full_matrices=False)
    comps = vt[:dims]
    # знак компонент у SVD произвольный — фиксируем, чтобы карта не переворачивалась от сборки к сборке
    comps *= np.sign(comps[np.arange(len(comps)), np.abs(comps).argmax(axis=1)])[:, None]
    return mean.astype(np.float32), comps.astype(np.float32)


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
