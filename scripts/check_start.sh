#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

FOLDER="$(mktemp -d)"
PHR_DB_PATH="$FOLDER/phr.db" PHR_OPEN_BROWSER=0 ./start.command >"$FOLDER/log" 2>&1 &
APP=$!
trap 'kill "$APP" 2>/dev/null || true; rm -rf "$FOLDER"' EXIT

for _ in {1..240}; do
  address="$(grep -oE 'http://[^ ]+/api/open[^ ]+' "$FOLDER/log" || true)"
  [[ -n "$address" ]] && break
  kill -0 "$APP" 2>/dev/null || break
  sleep 0.5
done
if [[ -z "$address" ]]; then
  echo 'The app did not start:' >&2
  tail -20 "$FOLDER/log" >&2
  exit 1
fi

APP_ROOT="${address%%/api/*}"
status() { curl -s -o "$FOLDER/page" -w '%{http_code}' "$@"; }

expect() {
  [[ "$1" == "$2" ]] && return
  echo "$3: expected $2, got $1" >&2
  exit 1
}

expect "$(status -L -c "$FOLDER/cookies" -b "$FOLDER/cookies" "$address")" 200 'opening the address'
grep -q 'id="root"' "$FOLDER/page"
expect "$(status -b "$FOLDER/cookies" "$APP_ROOT/api/people")" 200 'people, in the browser it opened'
expect "$(status "$APP_ROOT/api/people")" 403 'people, from anywhere else'
echo 'start.command opens the app, and only for the browser it opened'
