"""Модель последовательности (#24): SASRec — «что играют после этого».

По последним играм человека в порядке времени (до MAX_LEN) небольшой трансформер предсказывает следующую.
Вход — номера игр в строках каталога Recommender, выход — оценка для каждой из ~20 тыс. игр. Эмбеддинги
игр общие для входа и выхода. Обучается полным softmax по каталогу на историях обучающих игроков.

Нужен torch (группа зависимостей embed): uv sync --group embed.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

MAX_LEN = 50  # у игрока хранится до 50 последних игр


@dataclass
class SeqConfig:
    dim: int = 64
    layers: int = 2
    heads: int = 2
    dropout: float = 0.2
    lr: float = 1e-3
    batch: int = 128
    epochs: int = 30
    patience: int = 3  # эпох без улучшения на валидации до остановки
    seed: int = 0


def sequences(plays: pd.DataFrame, row: pd.Series) -> list[np.ndarray]:
    """Истории игроков: строки каталога в порядке last_played_at, только игры из каталога."""
    p = plays[plays.app_id.isin(row.index)].sort_values(["nickname", "last_played_at"])
    rows = row[p.app_id].to_numpy()
    bounds = np.flatnonzero(np.diff(pd.factorize(p.nickname)[0])) + 1
    return [s for s in np.split(rows, bounds) if len(s) >= 2]


def _pad(seqs: list[np.ndarray], length: int) -> np.ndarray:
    """Слева дополняет нулями; игры сдвинуты на +1 (0 — пустая позиция)."""
    out = np.zeros((len(seqs), length), dtype=np.int64)
    for k, s in enumerate(seqs):
        s = s[-length:]
        out[k, length - len(s) :] = s + 1
    return out


def _model(n_items: int, cfg: SeqConfig):
    import torch
    from torch import nn

    class SASRec(nn.Module):
        def __init__(self):
            super().__init__()
            self.items = nn.Embedding(n_items + 1, cfg.dim, padding_idx=0)
            self.pos = nn.Embedding(MAX_LEN, cfg.dim)
            layer = nn.TransformerEncoderLayer(
                cfg.dim, cfg.heads, cfg.dim * 2, cfg.dropout, batch_first=True, norm_first=True
            )
            self.encoder = nn.TransformerEncoder(layer, cfg.layers, enable_nested_tensor=False)
            self.norm = nn.LayerNorm(cfg.dim)
            self.drop = nn.Dropout(cfg.dropout)
            mask = torch.triu(torch.ones(MAX_LEN, MAX_LEN, dtype=torch.bool), diagonal=1)
            self.register_buffer("causal", mask)

        def hidden(self, seq):  # seq: B × L, 0 — пусто
            length = seq.shape[1]
            pos = torch.arange(length, device=seq.device)
            # пустые позиции обнуляются, как в оригинальном SASRec; маска пустых ключей не нужна: у пустой
            # позиции в начале все ключи были бы скрыты, внимание дало бы NaN и протекло во второй слой
            keep = (seq != 0).unsqueeze(-1)
            x = self.drop(self.items(seq) * cfg.dim**0.5 + self.pos(pos)[None]) * keep
            x = self.encoder(x, mask=self.causal[:length, :length])
            return self.norm(x)

        def logits(self, h):  # h: … × D → … × n_items
            return h @ self.items.weight[1:].T

    return SASRec()


def _device():
    import torch

    return torch.device("mps" if torch.backends.mps.is_available() else "cpu")


def _hit_rate(model, seqs: list[np.ndarray], device, k: int = 10, batch: int = 512) -> float:
    """HR@k следующей игры: по всем играм, кроме последней, угадать последнюю (уже сыгранные исключены)."""
    import torch

    hits = 0
    model.eval()
    with torch.no_grad():
        for start in range(0, len(seqs), batch):
            chunk = seqs[start : start + batch]
            x = torch.from_numpy(_pad([s[:-1] for s in chunk], MAX_LEN)).to(device)
            scores = model.logits(model.hidden(x)[:, -1]).float()
            for i, s in enumerate(chunk):
                scores[i, torch.from_numpy(s[:-1]).to(device)] = -torch.inf
            top = scores.topk(k, dim=1).indices.cpu().numpy()
            hits += sum(s[-1] in t for s, t in zip(chunk, top, strict=True))
    return hits / max(len(seqs), 1)


class SequenceModel:
    def __init__(self, model, n_items: int, cfg: SeqConfig):
        self.model, self.n_items, self.cfg = model, n_items, cfg
        self.device = next(model.parameters()).device

    @classmethod
    def train(
        cls, seqs: list[np.ndarray], n_items: int, cfg: SeqConfig | None = None, init: SequenceModel | None = None
    ) -> SequenceModel:
        """Обучение на историях; 5% игроков — валидация для ранней остановки по HR@10 следующей игры.

        init — продолжить обучение уже обученной модели (та же валидация: разбиение зависит только от seed)."""
        import torch
        from torch import nn

        cfg = cfg or SeqConfig()
        torch.manual_seed(cfg.seed)
        rng = np.random.default_rng(cfg.seed)
        order = rng.permutation(len(seqs))
        n_valid = max(1, len(seqs) // 20)
        valid = [seqs[i] for i in order[:n_valid]]
        train = [seqs[i] for i in order[n_valid:]]
        device = _device()
        model = init.model if init is not None else _model(n_items, cfg).to(device)
        opt = torch.optim.Adam(model.parameters(), lr=cfg.lr)
        loss_fn = nn.CrossEntropyLoss(ignore_index=-1)
        padded = _pad(train, MAX_LEN + 1)  # вход — первые MAX_LEN, цель — сдвиг на одну
        best, bad, t0 = -1.0, 0, time.time()
        best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        if init is not None:  # точка отсчёта — качество модели до продолжения
            best = _hit_rate(model, valid, device)
            log.info("продолжаем с HR@10 на валидации %.4f", best)
        for epoch in range(1, cfg.epochs + 1):
            model.train()
            perm = rng.permutation(len(padded))
            total = 0.0
            for start in range(0, len(perm), cfg.batch):
                b = torch.from_numpy(padded[perm[start : start + cfg.batch]]).to(device)
                x, y = b[:, :-1], b[:, 1:] - 1  # цель: строка каталога, −1 — пустая позиция
                y = torch.where(x == 0, torch.full_like(y, -1), y)  # нет входа — нет цели
                logits = model.logits(model.hidden(x))
                loss = loss_fn(logits.reshape(-1, n_items), y.reshape(-1))
                opt.zero_grad()
                loss.backward()
                opt.step()
                total += loss.item() * len(b)
            hr = _hit_rate(model, valid, device)
            log.info("эпоха %d: потери %.3f, HR@10 следующей игры на валидации %.4f [%.0f с]",
                     epoch, total / len(padded), hr, time.time() - t0)  # fmt: skip
            if hr > best:
                best, bad = hr, 0
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            else:
                bad += 1
                if bad >= cfg.patience:
                    break
        model.load_state_dict(best_state)
        model.eval()
        log.info("SASRec: лучшая HR@10 на валидации %.4f", best)
        return cls(model, n_items, cfg)

    def scores(self, history: list[int] | np.ndarray) -> np.ndarray:
        """Оценки всех игр как следующей после history (строки каталога по времени). Пустая история — нули."""
        import torch

        if len(history) == 0:
            return np.zeros(self.n_items, dtype=np.float32)
        with torch.no_grad():
            x = torch.from_numpy(_pad([np.asarray(history)], MAX_LEN)).to(self.device)
            return self.model.logits(self.model.hidden(x)[:, -1])[0].float().cpu().numpy()

    def save(self, path: Path) -> None:
        import torch

        torch.save({"state": self.model.state_dict(), "n_items": self.n_items, "cfg": asdict(self.cfg)}, path)

    @classmethod
    def load(cls, path: Path) -> SequenceModel:
        import torch

        blob = torch.load(path, map_location="cpu", weights_only=True)
        cfg = SeqConfig(**blob["cfg"])
        model = _model(blob["n_items"], cfg).to(_device())
        model.load_state_dict(blob["state"])
        model.eval()
        return cls(model, blob["n_items"], cfg)
