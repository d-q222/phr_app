#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

stop() {
  echo "$1" >&2
  exit 1
}

find_python() {
  local name
  for name in python3.14 python3.13 python3.12 python3; do
    if command -v "$name" >/dev/null && "$name" -c 'import sys; raise SystemExit(sys.version_info < (3, 12))'; then
      echo "$name"
      return
    fi
  done
  stop 'Install Python 3.12 or newer from python.org, then open this again.'
}

is_older() { [[ ! -e "$1" || -n "$(find "${@:2}" -newer "$1" -type f -print -quit)" ]]; }

if [[ ! -x .venv/bin/python ]]; then
  python="$(find_python)"
  "$python" -m venv .venv
fi
if is_older .venv/installed requirements.txt; then
  .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt || stop 'The Python parts could not be installed. Check the internet connection, then open this again.'
  touch .venv/installed
fi

if is_older web/dist/index.html web/src web/index.html web/package-lock.json web/vite.config.ts; then
  command -v npm >/dev/null || stop 'Install Node 24 from nodejs.org, then open this again.'
  if is_older web/node_modules/.package-lock.json web/package-lock.json; then
    npm ci --prefix web --silent --no-audit --no-fund || stop 'The page parts could not be installed. Check the internet connection, then open this again.'
  fi
  npm run build --prefix web --silent || stop 'The pages could not be built. Run npm run build --prefix web to see why.'
fi

exec .venv/bin/python -m backend.local
