#!/usr/bin/env sh
# Эмбеддинги описаний e5-small и e5-base и сравнение с TF-IDF (#7). Сначала scripts/ml/download_models.sh.
# Идёт сам, без терминала и без сна ноутбука; прерванный прогон продолжается повторным запуском:
#   nohup caffeinate -i scripts/ml/embed_and_eval.sh > data/eval/embed.log 2>&1 &
#   tail -f data/eval/embed.log
set -eu
cd "$(dirname "$0")/../.."
export HF_HUB_OFFLINE=1  # модели скачаны заранее, в сеть не ходим
mkdir -p data/eval
run() { uv run --group embed python -m recommender "$@"; }

for model in intfloat/multilingual-e5-small intfloat/multilingual-e5-base; do
  name=$(basename "$model")
  dir="data/embeddings/$(echo "$model" | sed 's#/#__#')"
  echo "== $model: эмбеддинги"
  run embed --model "$model"
  # контент отдельно с разным весом жанров и тегов (0 — только текст), затем гибрид
  for w in 0 0.5 1.0 1.5; do
    out="data/eval/$name-content-w$w.json"
    [ -f "$out" ] || { echo "== $name: контент, вес жанров и тегов $w"; run evaluate --parts content --meta-weight "$w" --text-embeddings "$dir" --out "$out"; }
  done
  for w in 1.0 1.5; do
    out="data/eval/$name-hybrid-w$w.json"
    [ -f "$out" ] || { echo "== $name: гибрид, вес жанров и тегов $w"; run evaluate --parts hybrid --meta-weight "$w" --text-embeddings "$dir" --out "$out"; }
  done
done
echo "== готово: результаты в data/eval/"
