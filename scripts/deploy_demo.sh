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

VERSION="$(git rev-parse origin/main)"
for _ in {1..12}; do
  RUN="$(gh run list --workflow verify.yml --event push --commit "$VERSION" --json databaseId --jq '.[0].databaseId // empty')"
  [[ -z "$RUN" ]] || break
  sleep 10
done
[[ -n "$RUN" ]] || stop 'GitHub did not start checking this version within two minutes.'
gh run watch "$RUN" --exit-status >/dev/null || stop 'GitHub did not pass this version, so it is not deployed.'
rm -rf web/public/proof web/public/proof.html
gh run download "$RUN" --name proof-page --dir web/public
grep -q 'Every promise held up on this version</h1>' web/public/proof.html || stop 'The proof page says not to trust this version.'
grep -q "data-version=\"$VERSION\"" web/public/proof.html || stop 'The proof page is about another version.'
npx --yes vercel deploy --prod --yes --build-env "VITE_VERSION=$VERSION"
exec python3 scripts/check_demo.py "$VERSION"
