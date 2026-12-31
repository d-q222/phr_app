# Handoff

The move from Streamlit to React, FastAPI and Electron is finished and on main. Updated 2026-12-30.

## Done
All merged:
- PRs 27 (web client on Vercel), 28 (AI text checked against the records) and 29 (typed schema, a
  one-transaction upgrade of the original file with an automatic backup, SQLite and PostgreSQL tests).
- PR 30, `feat/retire-streamlit`: the API with profile locks (`backend/access.py`, `db.limit_access`),
  every page in React, the Electron app (`desktop/`), the demo with recorded AI answers, and no Streamlit.
- Independent reviews of storage, the API and the web client. Every finding has a test, mostly in
  `tests/test_api_review.py`, `tests/test_storage.py` and `web/src/review.test.tsx`.
  Restores are also tested with random installs whose ids and times collide.

## Know before you start
- `./scripts/verify.sh` runs everything side by side and prints one line per check. Give it test names for a quick run.
  The browser walkthrough is separate: `npm run --prefix web walkthrough`. It drives the real app in Chrome on a temporary database.
- After an API change: `PHR_VERIFY_PYTHON_BIN=<python> npm run --prefix web api:types`.
- Routes take `OpenPerson`, never a bare `person_id`.
- `RECORD_TYPES` in `backend/records.py` drives every record page. A new field needs no new page code.
- `.vercelignore` is an allowlist; a new module the API imports must be added, and a test says so.
- Deploys are manual: `vercel deploy --prod --yes`, with `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` set from
  `.vercel/project.json`. Without them, a deploy from a git worktree links the main checkout instead and
  creates a second project. A hosted copy is always the read-only demo.
- Starting the merged app upgrades a real `data/phr.db`, after copying it to `data/backups/`.
- An AI key kept only in the old Streamlit secrets file is not read any more. Save it once in AI settings.

## Waiting on a decision
- Whether the AI provider should return structured choices instead of prose. Until then `ai_safety.py`
  lowers risk but is not a guarantee.
