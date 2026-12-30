# Handoff

Current state of the move from Streamlit to React, FastAPI and Electron. Updated 2026-12-31.

## Done
- PR 27 (web client on Vercel, read-only demo) and PR 28 (AI text checked against the records) are merged.
- PR 29, `feat/persistence`: typed schema, one-transaction upgrades, SQLite and PostgreSQL tests. Draft until a
  second independent review of the rework comes back clean.
- `feat/api`, on top of it: sessions and profile locks (`backend/access.py`), a second check in storage
  (`db.limit_access`), records, reports, AI and files over HTTP. One test sweeps every route with a locked profile.

## Next
1. React pages, all drawn from `GET /api/record-types` where they are record pages.
2. Electron: loopback only, random port, one token per launch.
3. Independent review and a full pass in the browser, then redeploy the demo.
4. Retire Streamlit and update the docs that describe it.

## Know before you start
- `./scripts/verify.sh` runs everything side by side and prints one line per check. Give it test names for a quick run.
- After an API change: `PHR_VERIFY_PYTHON_BIN=<python> npm run --prefix web api:types`.
- Routes take `OpenPerson`, never a bare `person_id`.
- `.vercelignore` is an allowlist; a new module the API imports must be added, and a test says so.
- Deploys are manual with the Vercel CLI.
- Merging PR 29 means the app upgrades a real `data/phr.db` on its next start, after backing it up.

## Waiting on a decision
- Whether the AI provider should return structured choices instead of prose. Until then `ai_safety.py`
  lowers risk but is not a guarantee.
