# Handoff

The app is finished as a local, free prototype, with a 3D body and the next visit first. The demo is live. Updated 2027-01-02.

## Done
- React client, FastAPI, SQLite, profile locks, typed schema with safe upgrades (PRs 27 to 31).
- The AI runs in Ollama on this computer. `ai_safety.py` shows a sentence only when the records prove it, and the app
  writes the answer itself when nothing can be shown (ADR-0005, PR 32).
- Health timeline draws notes, visits, results and medicines on one picture and tells the chosen month in words.
- The provider summary leads with questions and what the lab flagged, and counts whatever it leaves out (`doctor_summary.py`).
- The emergency card keeps recent critical results, severe notes and medicines that may still be taken.
- Home is a folder for the next visit: what to take, what to ask, print it. Results shows one test at a time with a date
  slider. `docs/design/README.md` says how it looks and why, and how a folder is kept without a new table.
- Home opens with a 3D body: systems, organs, what is worth raising and a question for each (`docs/body_map_prd.md`, top).
- Everything the old app did is here. `docs/migration_map.md` says where each screen went.
- The old Streamlit demo is frozen at tag `streamlit-final`; `app.py` only starts it. Its host installs the `dev` group of `uv.lock`
  and removes everything else, so `streamlit` has to stay in that group.
- `start.command` opens the app in a browser. There is no Mac app, online provider or key.
- "Stay healthy" gives official advice on movement, food, sleep and checkups for the person's age (`healthy_living.py`).
- A lab report can be chosen as a PDF (`pdf_text.py`) or pasted in (`lab_report.py`). Every line is matched whole or listed as not read.
- `docs/promises.toml` lists what the app promises. CI breaks the app on purpose to test each one and writes a proof page,
  live at `/proof.html`. AGENTS.md §10.1 has the commit lines a change needs.
- Random checks run on their own: made-up records on every change, random clicking after every merge and every night
  (`docs/current_system.md` §11). To repeat a clicking failure, download `explore` from the run and use
  `npx bombadil browser inspect`.
- On 2027-01-02 thousands of small random breaks were tried across the whole app. Unnoticed breaks fell from
  27 to about 12 in 100 (server) and from half to about 18 in 100 (web pages). `MAY_MISS_ANYWHERE` is now 25.
- Every mistake met so far is a check in `scripts/verify.sh` or CI. `docs/current_system.md` §11 lists them.

## Next
- The `Guard` workflow fails to start until the owner allows `pull_request_target` for `.github/workflows/guard.yml` in the
  Actions event policy. Then require `guard-from-main` and remove the bypass in the main branch rules.
- Read a scanned or photographed lab report with a local AI model.
- Try a real lab report PDF, a real patient-portal download and a real iPhone export. The readers were built from published formats only.

## Know before you start
- `./scripts/verify.sh` runs everything side by side, one line per check. `./scripts/verify.sh --lint` takes two seconds.
- Write no comments or docstrings: the build fails on them.
- After an API change: `npm run --prefix web api:types`. After a package change: `./scripts/lock.sh`.
- Do not run `./scripts/check_start.sh` and the web tests at once. Both use `web/node_modules`.
- `npm run --prefix web walkthrough` uses the real app in Chrome on a temporary database, in about 20 seconds, and saves a
  picture of every page. An interface change that renames a button or heading must update its steps in `web/walkthrough.mjs`.
- Routes take `OpenPerson`. A new route without it fails a test unless it is listed there.
- `RECORD_TYPES` in `backend/records.py` drives every record page. A new field needs no new page code.
- `.vercelignore` is an allowlist. A new module the API imports must be added, and a test says so.
- Deploy with `./scripts/deploy_demo.sh`, from a clean checkout equal to main. It checks the live demo afterwards.
- To let the model say something new, add its shape to `_grammar_of` with a test for what it could wrongly allow, then
  record the demo again with `python -m scripts.record_demo_answers demo_data/recorded_ai.json`.

- The AI check (`ai_safety.py`) let about 31 kinds of misleading sentence through until 2027-01-02. All are blocked and tested,
  but each of three searches found new ones. Expect more, and search again after changing `_grammar_of`.
- A fix to a file reader can lose what the old one kept. Import the same file with the old and the new version and compare.

## Not done
- Two visits on one day with the same title and provider become one on import, and the page says so. A birth date in the
  far future is accepted.
- No test notices a break in the 3D drawing of the body (`web/src/body/scene.ts`).
- An adversarial security review of the server. Tests cover locks, profile isolation, other sites, headers and file
  permissions, but nobody has attacked it on purpose.
- No try-out with a real patient, a screen reader, Safari or Firefox.
- An unused second Vercel project, `phr_app`, holds an old copy of the fictional demo.
