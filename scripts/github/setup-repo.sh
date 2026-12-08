#!/usr/bin/env bash
# Одноразовая настройка GitHub для yandex-games-recommender. Повторный запуск безопасен.
#
#   scripts/github/setup-repo.sh --dry-run   # показать, что будет сделано
#   scripts/github/setup-repo.sh             # применить
#
# Что делает:
#   1. переименовывает main → master (на GitHub и локально);
#   2. даёт участникам команды права write (без права обходить защиту);
#   3. настраивает merge: только squash, заголовок коммита = заголовок PR, автоудаление веток;
#   4. включает secret scanning и push protection;
#   5. создаёт метки;
#   6. защищает master двумя rulesets: «PR + CI для всех» и «approve лида»;
#   7. создаёт GitHub Project с полями «Слот» (если заданы SLOTS) и «Оценка (ч)» и привязывает его к репозиторию.
#
# Нужен gh с правами admin на репозиторий и scope project: gh auth refresh -s project
set -euo pipefail

OWNER="Crows-from-HSE"
REPO_NAME="yandex-games-recommender"
REPO="$OWNER/$REPO_NAME"
MEMBERS=(Neonchik4 rypleshhh)
PROJECT_TITLE="yandex-games-recommender · хакатон"
# Слоты по таймингу хакатона через запятую, например "1 · Сб 12–15,2 · Сб 15–18". Пусто — поле не создаётся.
SLOTS=""
GITHUB_ACTIONS_APP_ID=15368
REPO_ADMIN_ROLE_ID=5

DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

retry() { # до трёх попыток: сеть до GitHub иногда рвётся на TLS-рукопожатии
  local attempt
  for attempt in 1 2 3; do
    "$@" && return 0
    if ((attempt < 3)); then
      echo "Повтор через 3 с ($attempt/3)…" >&2
      sleep 3
    fi
  done
  return 1
}

run() {
  if ((DRY_RUN)); then
    printf '[dry-run]'; printf ' %q' "$@"; printf '\n'
  else
    retry "$@"
  fi
}

api_json() { # METHOD PATH JSON
  if ((DRY_RUN)); then
    printf '[dry-run] gh api -X %s %s\n%s\n' "$1" "$2" "$3"
  else
    retry gh api -X "$1" "$2" --input - --silent <<<"$3"
  fi
}

step "Проверка доступа"
gh auth status >/dev/null
permission=$(gh repo view "$REPO" --json viewerPermission --jq .viewerPermission)
[[ "$permission" == "ADMIN" ]] || { echo "Нужны права admin на $REPO (сейчас: $permission)"; exit 1; }
has_project_scope=0
gh auth status 2>&1 | grep -q "'project'" && has_project_scope=1

step "1. Ветка по умолчанию: main → master"
default_branch=$(gh repo view "$REPO" --json defaultBranchRef --jq .defaultBranchRef.name)
if [[ "$default_branch" == "main" ]]; then
  run gh api -X POST "repos/$REPO/branches/main/rename" -f new_name=master --silent
else
  echo "Уже: $default_branch"
fi
if git rev-parse --git-dir >/dev/null 2>&1; then
  git show-ref --verify --quiet refs/heads/main && run git branch -m main master
  run git fetch origin --prune
  run git branch --set-upstream-to=origin/master master
  run git remote set-head origin --auto
fi

step "2. Права участников"
for user in "${MEMBERS[@]}"; do
  run gh api -X PUT "repos/$REPO/collaborators/$user" -f permission=push --silent
done

step "3. Настройки merge"
run gh api -X PATCH "repos/$REPO" --silent \
  -F allow_squash_merge=true -F allow_merge_commit=false -F allow_rebase_merge=false \
  -F allow_auto_merge=true -F delete_branch_on_merge=true \
  -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=PR_BODY

step "4. Secret scanning и push protection"
api_json PATCH "repos/$REPO" '{
  "security_and_analysis": {
    "secret_scanning": {"status": "enabled"},
    "secret_scanning_push_protection": {"status": "enabled"}
  }
}'

step "5. Метки"
labels=(
  "feat|1f883d|Новая функциональность"
  "fix|d73a4a|Исправление бага"
  "core|5319e7|Каркас и общие модули"
  "docs|0075ca|Документация и презентация"
  "ci|6e7781|CI/CD и инфраструктура"
  "refactor|c5def5|Рефакторинг без изменения поведения"
  "test|bfd4f2|Тесты"
  "chore|ededed|Рутина"
  "question|d876e3|Нужен ответ или решение"
  "area:data|c2e0c6|Каталог игр: сбор, чистка, описания, жанры, картинки"
  "area:ml|fbca04|Представления игр, профиль интересов, ранжирование"
  "area:eval|f9d0c4|Метрики, сравнение персональной и базовой выдачи"
  "area:api|bfdadc|Бэкенд: выдача, ответы игрока, избранное"
  "area:web|0e8a16|Фронтенд: онбординг, карточка, кнопки и свайп, список «интересно»"
  "area:infra|d4c5f9|Репозиторий, Docker, деплой"
  "area:pitch|fef2c0|Превью, презентация, видео"
  "P0|b60205|Без этого нет демо"
  "P1|d93f0b|Заметно усиливает защиту"
  "P2|fbca04|Если останется время"
  "blocked|000000|Заблокировано, нужна помощь"
)
for entry in "${labels[@]}"; do
  IFS='|' read -r name color description <<<"$entry"
  run gh label create "$name" --repo "$REPO" --color "$color" --description "$description" --force
done

step "6. Защита master (rulesets)"
upsert_ruleset() { # NAME JSON
  local id
  id=$(gh api "repos/$REPO/rulesets" --jq ".[] | select(.name == \"$1\") | .id")
  if [[ -n "$id" ]]; then
    api_json PUT "repos/$REPO/rulesets/$id" "$2"
  else
    api_json POST "repos/$REPO/rulesets" "$2"
  fi
}

# Для всех без исключений: только PR, зелёные ci-ok и pr-rules, без force push и удаления.
upsert_ruleset "master: PR и зелёный CI" '{
  "name": "master: PR и зелёный CI",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
  "bypass_actors": [],
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 0,
      "dismiss_stale_reviews_on_push": false,
      "require_code_owner_review": false,
      "require_last_push_approval": false,
      "required_review_thread_resolution": false
    }},
    {"type": "required_status_checks", "parameters": {
      "strict_required_status_checks_policy": false,
      "required_status_checks": [
        {"context": "ci-ok", "integration_id": '"$GITHUB_ACTIONS_APP_ID"'},
        {"context": "pr-rules", "integration_id": '"$GITHUB_ACTIONS_APP_ID"'}
      ]
    }}
  ]
}'

# Approve от code owner (лида). Админ репозитория обходит это правило только в PR:
# свой PR лид мержит без approve, но PR и зелёный CI всё равно обязательны (ruleset выше).
upsert_ruleset "master: approve лида" '{
  "name": "master: approve лида",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
  "bypass_actors": [
    {"actor_id": '"$REPO_ADMIN_ROLE_ID"', "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}
  ],
  "rules": [
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 1,
      "dismiss_stale_reviews_on_push": true,
      "require_code_owner_review": true,
      "require_last_push_approval": false,
      "required_review_thread_resolution": false
    }}
  ]
}'

step "7. GitHub Project"
if ((!has_project_scope)); then
  echo "Пропускаю: у токена gh нет scope project. Выполни: gh auth refresh -s project — и запусти скрипт ещё раз."
  exit 0
fi
number=$(gh project list --owner "$OWNER" --format json --limit 100 \
  --jq ".projects[] | select(.title == \"$PROJECT_TITLE\") | .number")
if [[ -z "$number" ]]; then
  if ((DRY_RUN)); then
    run gh project create --owner "$OWNER" --title "$PROJECT_TITLE"
    echo "[dry-run] поля проекта создадутся после него"
    exit 0
  fi
  number=$(gh project create --owner "$OWNER" --title "$PROJECT_TITLE" --format json --jq .number)
fi
echo "Project #$number"
run gh project link "$number" --owner "$OWNER" --repo "$REPO_NAME"
fields=$(gh project field-list "$number" --owner "$OWNER" --format json --jq '.fields[].name')
[[ -z "$SLOTS" ]] || grep -qx "Слот" <<<"$fields" ||
  run gh project field-create "$number" --owner "$OWNER" --name "Слот" \
    --data-type SINGLE_SELECT --single-select-options "$SLOTS"
grep -qx "Оценка (ч)" <<<"$fields" ||
  run gh project field-create "$number" --owner "$OWNER" --name "Оценка (ч)" --data-type NUMBER

cat <<EOF

Готово. Осталось руками в интерфейсе Project #$number (API этого не умеет):
  - вид Board, сгруппированный по Assignees, чтобы видеть, кто чем занят;
  - в Status добавить колонку «In Review»;
  - Workflows → Auto-add to project: репозиторий $REPO_NAME.
EOF
