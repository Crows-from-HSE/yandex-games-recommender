#!/usr/bin/env sh
# Полный сбор со строкой прогресса: зависимости ставятся в .venv, данные пишутся в data/
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
python -m yagames full "$@"
