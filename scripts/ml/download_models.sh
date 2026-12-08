#!/usr/bin/env sh
# Зависимости и веса моделей для эмбеддингов описаний (#7): ~0,5 ГБ пакетов и ~1,6 ГБ весов в ~/.cache/huggingface.
#   scripts/ml/download_models.sh
set -eu
cd "$(dirname "$0")/../.."
uv sync --group embed
uv run --group embed python - <<'PY'
from huggingface_hub import snapshot_download

# только то, что нужно sentence-transformers: без onnx и openvino-копий весов
patterns = ["*.json", "*.txt", "*.model", "model.safetensors", "1_Pooling/*"]
for model in ("intfloat/multilingual-e5-small", "intfloat/multilingual-e5-base"):
    print(model, "→", snapshot_download(model, allow_patterns=patterns, ignore_patterns=["onnx/*", "openvino/*"]))
PY
