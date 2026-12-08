from __future__ import annotations

import numpy as np
import pytest

from recommender.build import build
from recommender.embed import embed_resumable, load_embeddings, model_dir, texts

from .conftest import PUZZLE_IDS, RACE_IDS


class FakeEncoder:
    """Вектор по словам кластера; может упасть на заданной пачке, как прерванный прогон."""

    def __init__(self, fail_on: int | None = None):
        self.calls = 0
        self.fail_on = fail_on

    def __call__(self, batch):
        self.calls += 1
        if self.calls == self.fail_on:
            raise KeyboardInterrupt
        out = np.array([[("гонки" in t) + 0.1, ("пазлы" in t) + 0.1, 0.1] for t in batch], dtype=np.float32)
        return out / np.linalg.norm(out, axis=1, keepdims=True)


def test_embed_resumes_after_interrupt(dataset, tmp_path):
    games = dataset.games
    ids, items = games.app_id.to_numpy(), texts(games, "query: ")
    out = model_dir(tmp_path, "org/model")
    with pytest.raises(KeyboardInterrupt):
        embed_resumable(ids, items, FakeEncoder(fail_on=3), out, chunk=16)
    assert len(list(out.glob("chunk_*.npy"))) == 2 and not list(out.glob("*.tmp.npy"))

    resumed = FakeEncoder()
    emb = embed_resumable(ids, items, resumed, out, chunk=16)
    assert resumed.calls == 2  # 60 игр по 16: досчитаны только две оставшиеся пачки
    assert emb.shape == (len(games), 3)
    np.testing.assert_allclose(emb, FakeEncoder()(items))


def test_embed_refuses_changed_catalog(dataset, tmp_path):
    games = dataset.games
    out = tmp_path / "m"
    embed_resumable(games.app_id.to_numpy(), texts(games, ""), FakeEncoder(), out, chunk=32)
    with pytest.raises(ValueError, match="каталог изменился"):
        embed_resumable(games.app_id.to_numpy()[:-1], texts(games, "")[:-1], FakeEncoder(), out, chunk=32)


def test_load_embeddings_aligns_by_app_id(tmp_path):
    np.save(tmp_path / "app_ids.npy", np.array([3, 1]))
    np.save(tmp_path / "embeddings.npy", np.array([[3.0, 3.0], [1.0, 1.0]], dtype=np.float32))
    out = load_embeddings(tmp_path, np.array([1, 2, 3]))
    np.testing.assert_allclose(out, [[1, 1], [0, 0], [3, 3]])


@pytest.mark.parametrize("parts", ["hybrid", "content", "cf"])
def test_build_with_text_embeddings_and_parts(dataset, tmp_path, parts):
    games = dataset.games
    out = tmp_path / "m"
    embed_resumable(games.app_id.to_numpy(), texts(games, ""), FakeEncoder(), out, chunk=64)
    rec = build(dataset, text_embeddings=out, parts=parts)
    assert rec.meta["parts"] == parts and rec.meta["text"] == "m"
    cards = rec.next(liked=[RACE_IDS[2]], k=5)
    assert all(c.app_id in RACE_IDS for c in cards)
    cards = rec.next(liked=[PUZZLE_IDS[2]], k=5)
    assert all(c.app_id in PUZZLE_IDS for c in cards)
