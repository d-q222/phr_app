#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

stop() {
  echo "$1" >&2
  exit 1
}

[[ -z "$(git status --porcelain)" ]] || stop 'Commit first: a deploy uploads the files as they are.'
git fetch -q origin main
[[ "$(git rev-parse 'HEAD^{tree}')" == "$(git rev-parse 'origin/main^{tree}')" ]] || stop 'These files differ from main on GitHub. Merge first.'
[[ -f .vercel/project.json ]] || stop 'This folder is not linked to the demo. Copy .vercel/project.json from the checkout that is.'

read_link() { python3 -c 'import json, sys; print(json.load(open(".vercel/project.json"))[sys.argv[1]])' "$1"; }
[[ "$(read_link projectName)" == phr-demo ]] || stop 'This folder is linked to a different Vercel project.'
VERCEL_ORG_ID="$(read_link orgId)" VERCEL_PROJECT_ID="$(read_link projectId)"
export VERCEL_ORG_ID VERCEL_PROJECT_ID

VERSION="$(git rev-parse HEAD)"
npx --yes vercel deploy --prod --yes --build-env "VITE_VERSION=$VERSION"
exec python3 scripts/check_demo.py "$VERSION"
