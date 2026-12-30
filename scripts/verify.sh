#!/usr/bin/env bash
# Every check a pull request must pass, run side by side. Prints one line per check, and the end of
# the log for one that fails.
#
#   ./scripts/verify.sh                                  everything
#   ./scripts/verify.sh tests/test_basic.py -k profile   lint plus the tests you name
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# A git worktree has no .venv of its own, so fall back to the main checkout's.
MAIN_CHECKOUT="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || pwd)")"
PYTHON_BIN="${PHR_VERIFY_PYTHON_BIN:-}"
for candidate in .venv/bin/python "$MAIN_CHECKOUT/.venv/bin/python" "$(command -v python3 || true)" python; do
  [[ -z "$PYTHON_BIN" && -x "$candidate" ]] && PYTHON_BIN="$candidate"
done
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(sys.version_info < (3, 12))'; then
  echo 'ERROR: Python 3.12+ is required. Recreate .venv with: python3.12 -m venv .venv' >&2
  exit 1
fi
if ! "$PYTHON_BIN" -c 'import ruff, xdist, alembic' 2>/dev/null; then
  echo "ERROR: missing packages. Run: $PYTHON_BIN -m pip install -r requirements.txt" >&2
  exit 1
fi

LOGS="$(mktemp -d)"
trap 'rm -rf "$LOGS"' EXIT
NAMES=() PIDS=()

check() { # name, command...
  local name="$1"; shift
  ( SECONDS=0; status=0; "$@" >"$LOGS/$name" 2>&1 || status=$?; echo "$SECONDS" >"$LOGS/$name.time"; exit "$status" ) &
  NAMES+=("$name") PIDS+=("$!")
}

lint() {
  "$PYTHON_BIN" -m ruff check .
  "$PYTHON_BIN" -m compileall -q -x '(^|/)(\.venv|\.git|\.claude|node_modules|\.pytest_cache|data)(/|$)' .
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
  # The client's toolchain supports Node 24; prefer an installed one over whatever is on PATH.
  local node; node="$(ls -d "${NVM_DIR:-$HOME/.nvm}"/versions/node/v24.* 2>/dev/null | tail -1)"
  [[ -n "$node" ]] && PATH="$node/bin:$PATH"
  cd web
  [[ -d node_modules ]] || npm ci --silent
  local pids=()
  npx tsc --noEmit & pids+=("$!")
  npx vite build --logLevel warn & pids+=("$!")
  npx vitest run --silent & pids+=("$!")
  # The client is typed from the API, so a route change that would break a page fails here.
  ( cd .. && "$PYTHON_BIN" -m scripts.export_openapi --check ) & pids+=("$!")
  local failed=0 pid; for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
  return "$failed"
}

check lint lint
if (($#)); then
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
