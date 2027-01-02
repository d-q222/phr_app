#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

FOLDER="$(mktemp -d)"
trap 'rm -rf "$FOLDER"' EXIT

if [[ "${1:-}" == --check ]]; then uv lock -q --check; else uv lock -q "$@"; fi
uv export -q --locked --no-header --no-annotate --extra files --no-dev -o "$FOLDER/requirements.txt"
uv export -q --locked --no-header --no-annotate --extra files --no-dev --group checks -o "$FOLDER/requirements-dev.txt"
for name in requirements.txt requirements-dev.txt; do
  if [[ "${1:-}" != --check ]]; then
    cp "$FOLDER/$name" "$name"
  elif ! cmp -s "$FOLDER/$name" "$name"; then
    echo "$name is out of date. Run: ./scripts/lock.sh" >&2
    exit 1
  fi
done
