#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

MAIN_CHECKOUT="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || pwd)")"
PYTHON_BIN="${PHR_VERIFY_PYTHON_BIN:-}"
for candidate in .venv/bin/python "$MAIN_CHECKOUT/.venv/bin/python" "$(command -v python3 || true)" python; do
  [[ -z "$PYTHON_BIN" && -x "$candidate" ]] && PYTHON_BIN="$candidate"
done
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(sys.version_info < (3, 12))'; then
  echo 'ERROR: Python 3.12+ is required. Recreate .venv with: python3.12 -m venv .venv' >&2
  exit 1
fi
if ! "$PYTHON_BIN" -c 'import alembic, ruff, ty, vulture, xdist; import importlib.metadata as m; m.version("shellcheck-py"); m.version("actionlint-py")' 2>/dev/null; then
  echo "ERROR: missing packages. Run: $PYTHON_BIN -m pip install -r requirements-dev.txt" >&2
  exit 1
fi

LOGS="$(mktemp -d)"
trap 'rm -rf "$LOGS"' EXIT
NAMES=() PIDS=()

check() {
  local name="$1"; shift
  ( SECONDS=0; status=0; "$@" >"$LOGS/$name" 2>&1 || status=$?; echo "$SECONDS" >"$LOGS/$name.time"; exit "$status" ) &
  NAMES+=("$name") PIDS+=("$!")
}

all_of() {
  local pids=() pid failed=0 command
  for command in "$@"; do bash -c "$command" & pids+=("$!"); done
  for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
  return "$failed"
}

lint() {
  local bin; bin="$(dirname "$PYTHON_BIN")"
  all_of \
    "'$PYTHON_BIN' -m ruff check -q ." \
    "'$PYTHON_BIN' -m ruff format -q --check . || { echo 'Run: ruff format .'; exit 1; }" \
    "'$PYTHON_BIN' -m ty check --no-progress --python '$PYTHON_BIN' --output-format concise" \
    "git ls-files -coz --exclude-standard '*.py' ':!backend/migrations' | xargs -0 '$PYTHON_BIN' -m vulture | { ! grep -v 'unused variable'; }" \
    "'$PYTHON_BIN' scripts/check_project.py" \
    "'$PYTHON_BIN' scripts/prove.py --check" \
    "git ls-files -coz --exclude-standard '*.sh' '*.command' | xargs -0 '$bin/shellcheck' --exclude=SC2329" \
    "'$bin/actionlint' -shellcheck= -pyflakes=" \
    "! command -v uv >/dev/null || ./scripts/lock.sh --check"
}

tests() { "$PYTHON_BIN" -m pytest -q --tb=short "$@"; }

postgres_tests() {
  if [[ -z "${PHR_TEST_POSTGRES_URL:-}" ]]; then
    docker start phr-test-pg >/dev/null 2>&1 || docker run -d --name phr-test-pg -p 127.0.0.1:55432:5432 \
      -e POSTGRES_PASSWORD=test -e POSTGRES_INITDB_ARGS='--locale=C --encoding=UTF8' \
      --tmpfs /var/lib/postgresql/data postgres:17-alpine -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_locks_per_transaction=256 >/dev/null
    for _ in {1..60}; do docker exec phr-test-pg pg_isready -q -h 127.0.0.1 && break; sleep 0.5; done
    export PHR_TEST_POSTGRES_URL=postgresql+psycopg://postgres:test@127.0.0.1:55432/postgres
  fi
  tests -n 8
}

web() {
  local node; node="$(find "${NVM_DIR:-$HOME/.nvm}/versions/node" -maxdepth 1 -name 'v24.*' 2>/dev/null | sort -V | tail -1)"
  [[ -n "$node" ]] && PATH="$node/bin:$PATH"
  cd web
  [[ -d node_modules ]] || npm ci --silent
  all_of \
    'npx tsc --noEmit' \
    'npx oxlint --quiet --deny-warnings' \
    'npx knip --no-progress' \
    'npx vite build --logLevel warn' \
    'npx vitest run --silent' \
    "cd .. && '$PYTHON_BIN' -m scripts.export_openapi --check"
}

check lint lint
if [[ "${1:-}" == --lint ]]; then
  true
elif (($#)); then
  check tests tests "$@"
else
  check tests tests -n "${PHR_VERIFY_WORKERS:-8}"
  check web web
  if [[ -n "${PHR_TEST_POSTGRES_URL:-}" ]] || docker info >/dev/null 2>&1; then
    check postgres postgres_tests
  else
    echo 'skip  postgres  Docker is not running; CI runs these'
  fi
fi

failed=0
for index in "${!PIDS[@]}"; do
  name="${NAMES[$index]}"
  if wait "${PIDS[$index]}"; then
    printf 'ok    %-9s %ss  %s\n' "$name" "$(cat "$LOGS/$name.time")" "$(grep -E '[0-9]+ passed' "$LOGS/$name" | tail -1 || true)"
  else
    failed=1
    printf 'FAIL  %-9s\n' "$name"
    grep -vE '^\.+ *(\[ *[0-9]+%\])?$|^=+ warnings|Warning' "$LOGS/$name" | tail -"${PHR_VERIFY_LINES:-40}"
  fi
done
exit "$failed"
