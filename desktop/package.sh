#!/usr/bin/env bash
# Build "Family Health Record.app" for this Mac in desktop/build. It carries its own Python, and
# keeps its records in ~/Library/Application Support/Family Health Record. It is not signed.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
BUILD="$PWD/build"
rm -rf "$BUILD" && mkdir -p "$BUILD"

(cd ../web && npx vite build --logLevel warn) & WEB=$!
uv venv -q --python 3.12 "$BUILD/python"
uv pip install -q --python "$BUILD/python/bin/python" -r requirements.txt
"$BUILD/python/bin/python" -m PyInstaller --noconfirm --log-level ERROR --name phr-server --paths .. \
  --distpath "$BUILD" --workpath "$BUILD/work" --specpath "$BUILD" \
  --add-data "$PWD/../backend/migrations:backend/migrations" --collect-submodules backend \
  --hidden-import logging.config ../backend/desktop.py
wait "$WEB"
npx electron-packager . --out "$BUILD" --overwrite --prune --asar --ignore '^/(build|test|package\.sh|requirements\.txt)' \
  --app-bundle-id local.family-health-record --extra-resource "$BUILD/phr-server" --extra-resource ../web/dist
rm -rf "$BUILD/python" "$BUILD/work" "$BUILD/phr-server" "$BUILD/phr-server.spec"
ls -d "$BUILD"/*/*.app
