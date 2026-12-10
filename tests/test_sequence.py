from __future__ import annotations

import copy
import importlib.util
import subprocess
import sys

import numpy as np
import pytest

from recommender import Recommender
from recommender.rerank import FEATURES, Context, features
from recommender.sequence import MAX_LEN, NumpySequence

from .conftest import PUZZLE_IDS, RACE_IDS


def random_sequence(n_items: int, dim: int = 8, heads: int = 2, seed: int = 0) -> NumpySequence:
    rng = np.random.default_rng(seed)
    w = {
        "items.weight": rng.standard_normal((n_items + 1, dim)).astype(np.float32),
        "pos.weight": rng.standard_normal((MAX_LEN, dim)).astype(np.float32),
        "norm.weight": np.ones(dim, np.float32),
        "norm.bias": np.zeros(dim, np.float32),
    }
    p = "encoder.layers.0."
    shapes = {
        "self_attn.in_proj_weight": (3 * dim, dim), "self_attn.in_proj_bias": (3 * dim,),
        "self_attn.out_proj.weight": (dim, dim), "self_attn.out_proj.bias": (dim,),
        "linear1.weight": (2 * dim, dim), "linear1.bias": (2 * dim,),
        "linear2.weight": (dim, 2 * dim), "linear2.bias": (dim,),
        "norm1.weight": (dim,), "norm1.bias": (dim,), "norm2.weight": (dim,), "norm2.bias": (dim,),
    }  # fmt: skip
    for k, shape in shapes.items():
        w[p + k] = (0.3 * rng.standard_normal(shape)).astype(np.float32)
    return NumpySequence(w, heads)


def test_numpy_sequence_shapes_and_save(tmp_path):
    seq = random_sequence(30)
    s = seq.scores([1, 2, 3])
    assert s.shape == (30,) and np.isfinite(s).all()
    assert (seq.scores([]) == 0).all()
    seq.save(tmp_path / "s.npz")
    np.testing.assert_allclose(NumpySequence.load(tmp_path / "s.npz").scores([1, 2, 3]), s, rtol=1e-6)


def test_numpy_matches_torch():
    """Отдельным процессом: torch и LightGBM (тесты реранкера) в одном процессе на macOS зависают —
    две библиотеки OpenMP. В сервисе torch нет: SASRec работает на numpy."""
    if importlib.util.find_spec("torch") is None:
        pytest.skip("нет torch: uv sync --group embed")
    code = """
import numpy as np
from recommender.sequence import SeqConfig, SequenceModel
rng = np.random.default_rng(0)
seqs = [(rng.integers(0, 20) + np.arange(rng.integers(4, 12))) % 20 for _ in range(300)]
model = SequenceModel.train(seqs, 20, SeqConfig(dim=16, epochs=2, batch=64))
npm = model.to_numpy()
for h in ([3], [1, 2, 3, 4], list(range(20)) * 3):
    np.testing.assert_allclose(npm.scores(h), model.scores(h), rtol=1e-4, atol=1e-4)
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]


def test_sequence_in_recommender_candidates_features_and_artifacts(rec, tmp_path):
    r = copy.copy(rec)
    r.sequence = random_sequence(len(r.games))
    cand, formula, ctx, _ = r.candidates([RACE_IDS[1]], [], [], [RACE_IDS[1]])
    assert ctx.seq is not None and len(cand)
    x = features(r, ctx, cand[:5], formula)
    assert np.isfinite(x[:, FEATURES.index("seq_score")]).all()
    no_like = features(r, Context(), cand[:5], formula)
    assert np.isnan(no_like[:, FEATURES.index("seq_rank")]).all()  # без «интересно» SASRec молчит
    r.save(tmp_path)
    loaded = Recommender.load(tmp_path)
    assert loaded.sequence is not None
    a = [c.app_id for c in loaded.next(liked=[PUZZLE_IDS[2]], k=5)]
    assert a == [c.app_id for c in r.next(liked=[PUZZLE_IDS[2]], k=5)]


def test_build_with_ranker_and_sequence(dataset, tmp_path):
    from recommender.build import build_with_ranker

    seq = random_sequence(len(dataset.games))
    rec = build_with_ranker(dataset, ranker_users=40, sequence=seq)
    assert rec.sequence is seq and rec.ranker is not None
    rec.save(tmp_path)
    loaded = Recommender.load(tmp_path)
    assert loaded.sequence is not None and loaded.ranker is not None
    assert len(loaded.next(liked=[RACE_IDS[1]], shown=[RACE_IDS[1]], k=3)) == 3
    with pytest.raises(ValueError, match="другом каталоге"):
        build_with_ranker(dataset, ranker_users=40, sequence=random_sequence(len(dataset.games) + 5))
