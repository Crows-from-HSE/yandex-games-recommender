#!/usr/bin/env bash
# Артефакты модели через GitHub Release (#44): упаковать, выложить, скачать на стенд.
#
#   scripts/model_release.sh package data/release/model          → data/release/model-ГГГГ-ММ-ДД.tar.gz и .sha256
#   scripts/model_release.sh publish data/release/model          → релиз model-ГГГГ-ММ-ДД с архивом (нужен gh)
#   scripts/model_release.sh fetch model-ГГГГ-ММ-ДД artifacts    → скачать, проверить sha256, подменить папку
#
# fetch работает без gh, только curl: репозиторий публичный. Подробности — docs/model-release.md.
set -euo pipefail

REPO="${MODEL_REPO:-Crows-from-HSE/yandex-games-recommender}"

sha() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }

meta() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1/meta.json" "$2"; }

package() {
  local dir="$1" date out tar
  [ -f "$dir/meta.json" ] || { echo "в $dir нет meta.json — это не папка артефактов" >&2; exit 1; }
  date="$(meta "$dir" built_at)"
  out="$(cd "$(dirname "$dir")" && pwd)"
  tar="$out/model-$date.tar.gz"
  tar -czf "$tar" -C "$dir" .
  (cd "$out" && sha "$(basename "$tar")" > "$(basename "$tar").sha256")
  echo "$tar"
}

publish() {
  local dir="$1" tar tag date version ranker sequence notes
  tar="$(package "$dir")"
  tag="$(basename "$tar" .tar.gz)"
  date="$(meta "$dir" built_at)"
  version="$(meta "$dir" version)"
  [ -f "$dir/ranker.txt" ] && ranker="есть" || ranker="нет"
  [ -f "$dir/sasrec.npz" ] && sequence="есть" || sequence="нет"
  notes="Артефакты модели «Во что сыграть дальше?»: версия $version, собраны $date.
Реранкер: $ranker, SASRec: $sequence. Только каталог игр и веса модели, без ников и историй игроков.
Код сборки: $(git rev-parse --short HEAD).

Стенд в Docker: \`deploy/fetch-artifacts.sh $tag\`; локально: \`scripts/model_release.sh fetch $tag artifacts\` (docs/model-release.md)."
  if gh release view "$tag" --repo "$REPO" >/dev/null 2>&1; then
    gh release upload "$tag" "$tar" "$tar.sha256" --repo "$REPO" --clobber
  else
    # тег — на коммит с кодом, которым собрана модель: сборку можно повторить
    gh release create "$tag" "$tar" "$tar.sha256" --repo "$REPO" --title "Модель $date" --notes "$notes" \
      --target "$(git rev-parse HEAD)"
  fi
  echo "выложено: https://github.com/$REPO/releases/tag/$tag"
}

fetch() {
  local tag="$1" dest="$2" tmp url
  url="${MODEL_URL:-https://github.com/$REPO/releases/download/$tag}"  # MODEL_URL — зеркало или проверка
  tmp="$(mktemp -d)"
  trap "rm -rf '$tmp'" EXIT  # путь подставляется сейчас: после выхода из функции local tmp уже нет
  curl -fsSL -o "$tmp/$tag.tar.gz" "$url/$tag.tar.gz"
  curl -fsSL -o "$tmp/$tag.tar.gz.sha256" "$url/$tag.tar.gz.sha256"
  (cd "$tmp" && sha -c "$tag.tar.gz.sha256" >/dev/null)
  rm -rf "$dest.new" && mkdir -p "$dest.new"
  tar -xzf "$tmp/$tag.tar.gz" -C "$dest.new"
  # подмена целиком: сервер не увидит наполовину распакованную папку
  rm -rf "$dest.old"
  if [ -d "$dest" ]; then mv "$dest" "$dest.old"; fi
  mv "$dest.new" "$dest"
  rm -rf "$dest.old"
  echo "модель $tag в $dest: версия $(meta "$dest" version), собрана $(meta "$dest" built_at)"
}

case "${1:-}" in
  package) package "${2:?папка артефактов}" ;;
  publish) publish "${2:?папка артефактов}" ;;
  fetch) fetch "${2:?тег релиза model-ГГГГ-ММ-ДД}" "${3:?куда положить}" ;;
  *) sed -n '2,9p' "$0"; exit 1 ;;
esac
