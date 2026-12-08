"""Эмбеддинги «название + описание» предобученной моделью предложений (группа зависимостей embed).

    uv sync --group embed
    uv run --group embed python -m recommender embed --model intfloat/multilingual-e5-base

Считается пачками по CHUNK игр, каждая пачка сразу пишется на диск в data/embeddings/<модель>/.
Прерванный прогон (Ctrl+C, сон ноутбука, падение) продолжается повторным запуском той же команды.
На стенде модель не нужна: векторы игр считаются заранее и попадают в артефакты через build.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

CHUNK = 512
DEFAULT_DIR = Path("data/embeddings")
MAX_TOKENS = 256  # описания короткие: медиана 513 символов, 95% до 970

Encoder = Callable[[Sequence[str]], np.ndarray]


def model_dir(root: Path, model: str) -> Path:
    return root / model.replace("/", "__")


def texts(games: pd.DataFrame, prefix: str) -> list[str]:
    return (prefix + games.title.fillna("") + ". " + games.description.fillna("")).tolist()


def embed_resumable(
    app_ids: np.ndarray, items: list[str], encode: Encoder, out: Path, chunk: int = CHUNK
) -> np.ndarray:
    """Считает эмбеддинги пачками с сохранением; готовые пачки при повторном запуске пропускаются."""
    out.mkdir(parents=True, exist_ok=True)
    ids_path = out / "app_ids.npy"
    if ids_path.exists():
        if not np.array_equal(np.load(ids_path), app_ids):
            raise ValueError(f"{out}: каталог изменился с прошлого запуска, удалите папку и запустите заново")
    else:
        np.save(ids_path, app_ids)

    t0, done_now, starts = time.time(), 0, range(0, len(items), chunk)
    for n, start in enumerate(starts, 1):
        path = out / f"chunk_{start:06d}.npy"
        if path.exists():
            continue
        emb = np.asarray(encode(items[start : start + chunk]), dtype=np.float32)
        tmp = path.with_suffix(".tmp.npy")
        np.save(tmp, emb)
        tmp.rename(path)  # пачка либо записана целиком, либо её нет
        done_now += len(emb)
        speed = done_now / (time.time() - t0)
        left = sum(1 for s in starts[n:] if not (out / f"chunk_{s:06d}.npy").exists()) * chunk
        log.info("пачка %d/%d, %.1f игр/с, осталось ~%.0f мин", n, len(starts), speed, left / speed / 60)

    result = np.concatenate([np.load(out / f"chunk_{s:06d}.npy") for s in starts])
    np.save(out / "embeddings.npy", result)
    log.info("готово: %s → %s", result.shape, out / "embeddings.npy")
    return result


def sentence_encoder(model: str, batch_size: int) -> tuple[Encoder, str]:
    """Кодировщик sentence-transformers на MPS, CUDA или CPU и префикс для текста."""
    import torch
    from sentence_transformers import SentenceTransformer

    device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
    st = SentenceTransformer(model, device=device)
    st.max_seq_length = MAX_TOKENS
    log.info("модель %s на %s", model, device)
    # e5 обучены с префиксами; для симметричного сходства «игра ↔ игра» авторы советуют query: с обеих сторон
    prefix = "query: " if "e5" in model else ""

    def encode(batch: Sequence[str]) -> np.ndarray:
        return st.encode(list(batch), batch_size=batch_size, normalize_embeddings=True, convert_to_numpy=True)

    return encode, prefix


def load_embeddings(path: Path, app_ids: np.ndarray) -> np.ndarray:
    """Эмбеддинги из папки модели в порядке app_ids; игры без эмбеддинга получают нулевой вектор."""
    emb = np.load(path / "embeddings.npy")
    row = pd.Series(np.arange(len(emb)), index=np.load(path / "app_ids.npy"))
    out = np.zeros((len(app_ids), emb.shape[1]), dtype=np.float32)
    known = np.isin(app_ids, row.index)
    out[known] = emb[row[app_ids[known]].to_numpy()]
    if not known.all():
        log.warning("%d игр без эмбеддинга: пересчитайте embed по свежему каталогу", (~known).sum())
    return out
