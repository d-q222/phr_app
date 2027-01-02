# Current System

How the app works today. `docs/domain_invariants.md` says what must always hold. `AGENTS.md` sets the
rules for changing it. `docs/CODEBASE_SWEEP.md` is history, kept for its `Open P1` tracker.

## 1. What it is

A family health record kept on one computer. One SQLite file holds every profile. It is a prototype:
not a medical device, not a diagnosis tool, not for emergencies, not ready for HIPAA use.

It runs three ways:

| Way | What runs | Data |
|---|---|---|
| On your computer | `start.command`: one local server, opened in the browser | A real file |
| Development | `uvicorn backend.asgi:app` plus the Vite dev server | A real file |
| Hosted demo (Vercel) | Static web client plus the API | Fictional records. Changes stay in the visitor's tab |

## 2. Layers and owners

| Layer | Files | Owns |
|---|---|---|
| Start | `start.command`, `backend/local.py` | Installing, building, the one-time address, opening the browser |
| Web client | `web/src` (React, TypeScript, Vite) | Pages, forms, charts (`web/src/charts`) |
| Routes | `backend/main.py`, `records.py`, `reports.py`, `visits.py`, `transfer.py` | HTTP shape, status codes |
| Access | `backend/access.py` | Sessions, locks, which profile a request may touch |
| Services | `services.py`, `visit_services.py`, `body_map_*.py`, `condition_*.py` | Profile-scoped queries and summaries |
| Rules | `validation.py`, `models.py` | Validation messages, controlled vocabularies |
| Concerns | `concerns.py`, `health_library.py` | What is worth raising, by fixed rules, and the plain explanation of each test and organ |
| Stay healthy | `healthy_living.py` | What official guidelines advise at the person's age, with their own readings beside it. It never says a reading meets the advice |
| Doctor's summary | `doctor_summary.py` | Questions first, then what the lab flagged, medicines and allergies. It counts whatever it does not list |
| Interchange | `imports_exports.py`, `fhir.py`, `ccda.py`, `hospital_records.py`, `apple_health.py`, `incoming.py`, `clinical_codes.py` | CSV, JSON backup, FHIR R4 and R5, hospital summaries, Apple Health exports |
| AI | `ai_chat.py`, `ai_safety.py`, `ai_notices.py`, `ai_config.py`, `insights.py` | Answers, the output check, urgent questions, the local model, the rule-based report |
| Storage | `db.py`, `backend/models.py` | Connections, allowlisted reads and writes, the schema |
| Upgrades | `backend/upgrade.py`, `backend/migrations/` | Bringing an old file to the current schema |

`db.py` uses SQLAlchemy Core over the tables in `backend/models.py`. Records travel as plain dicts.
Request bodies for records are dicts too, checked against the field list and `validation.py`.

The six main pages and the "All records" index are listed in `web/src/pages/index.ts`. Home comes from one request,
`GET /api/people/{person_id}/home`. What a visit's folder holds is kept as reminders: `docs/design/README.md`.

## 3. A request's path

The client calls the API with types generated from the OpenAPI schema (`web/src/api/schema.ts`).
The `guard` middleware in `backend/main.py` runs first:

1. If the app was opened by `start.command` and the browser lacks its cookie, answer 403.
2. For a write: refuse it in the demo, and refuse it when `Origin` names another host.
3. Set `db.limit_access(())`, so the request may touch nobody's records.
4. Mark every response `Cache-Control: no-store` and add `SECURITY_HEADERS`. `vercel.json` sends the same ones.

Outside the demo, only the hosts `127.0.0.1` and `localhost` are accepted.

**Read.** `GET /api/people/{person_id}/records/{table}` depends on `OpenPerson`. That finds the
profile (404), checks the lock (423), then widens access to that one id. The route calls
`services.list_items`, which calls `db.list_records`, which checks access again.

**Write.** Same entry. `backend/records.py` refuses unknown fields, runs the validator for the table,
normalizes with `validation.clean_payload`, then calls `services.create_item`, `update_item` or
`delete_item`. An update or delete matches on `id` and `person_id` in one statement. No match raises
`db.RecordNotFound`, which answers 404.

**Import.** The file is the request body, at most 100 MB. CSV imports are for one open profile. FHIR
and backup imports can write to any profile, so they depend on `open_everyone`: every protected
profile must be unlocked. Each import is one transaction (`db.write_transaction` or
`db.import_all_tables`). Any failure changes nothing and answers 422. Rows that fail validation are
skipped and listed for CSV and FHIR. A backup restore rejects the whole file instead. "Clear
existing" with FHIR is refused when the bundle cannot restore what would be deleted
(`fhir.refuse_unrestorable_clear`). A backup from another install adds its people under new ids, because
both number them from 1. A FHIR record that names someone the bundle does not hold is skipped. The
lock is checked after the file has arrived.

**Apple Health.** `POST /api/people/{person_id}/import/apple-health` takes the iPhone's `export.zip` or its `export.xml`,
for one open profile. The whole file is read before the transaction opens. `export.xml` is streamed through expat. Its
inline DTD is skipped, because some iOS versions write one that is not valid XML, and any `<!ENTITY` is refused. Nothing in the
zip is written to disk. Limits on its entries and unpacked size are constants in `incoming.py`. A reading is matched to
an earlier one by source "Apple Health", metric and day (blood pressure: the exact time). Hospital records are matched
by the columns in `incoming.SAME_RECORD`; one already here is never changed. A record file naming two patients is skipped.

**Lab reports.** `POST /api/people/{person_id}/read/lab-report` takes pasted text and saves nothing. `lab_report.py`
matches each line as a whole: name, result, flag, an earlier result with its date, unit and range. Anything left over
means the line is not read. `POST /api/people/{person_id}/import/lab-report` takes the same text, the day and the line
numbers the person ticked, and reads the text again, so the page cannot change a result on the way.

**PDFs.** `POST /api/people/{person_id}/read/pdf` turns a PDF into text and saves nothing; the page then reads that text as
if it were pasted. `pdf_text.py` uses pypdf to open the file, its fonts and its drawing steps, and places each piece of text
itself. pypdf's own text output was tried first and joined a raised 1 to 95, giving 951, and put text inside a form on
another row. A digit whose size, height or spacing differs from the character before it gets a `^`, which keeps the line
from being read. Hidden and sideways text, form fields, fonts that do not name their letters and pages without text are
left out, and their pages are named. `MOST_PAGES` and `MOST_BYTES` bound the work. pypdf is loaded only when a PDF is opened,
because the demo does not install it.

**Hospital records.** `POST /api/people/{person_id}/import/health-record` takes one file for one open profile.
`hospital_records.py` finds out what it is, `ccda.py` or `fhir.py` turns it into records, and a birth date that is not the
profile's refuses the whole file. XML with a document type is refused, and so is nesting past `ccda.DEEPEST`. `incoming.py`
holds the zip limits and the saving that Apple Health uses too.

**AI question.** `POST .../chat` calls `ai_chat.ask`. It lists that profile's records, asks the local model, and
gives the reply to `ai_safety.Gate`, which keeps only sentences it can prove. With no model, or nothing kept, the
app writes the answer from the same records. `POST .../insights` takes one `focus` and returns
the app's own report on it, and with `use_ai` a report made the same way as an answer. `insights.REPORTS` pairs each focus
with the function that writes it and the kinds of record the model may see.

## 4. Access rules

- A profile password is a lock on a shared computer, not an account. There are no user accounts.
  A profile without a password is open to anyone using the app.
- Passwords are stored as PBKDF2-HMAC-SHA256 hashes (`security.py`). A hint is readable by anyone.
- Unlocking records the profile in an in-memory session, named by an `HttpOnly`, `SameSite=Strict`
  cookie on `/api`. It ends after 15 quiet minutes, after 8 hours, on a password change, and when the
  app stops.
- Five password tries per profile in 30 seconds, then 429.
- A locked profile is listed as "Protected profile", with its id and hint only.
- Exports and imports covering everyone need every protected profile unlocked.
- Two layers: the route asks who may see (`backend/access.py`), and `db.py` refuses anything outside
  that (`db.limit_access`, `AccessDenied`). A `person_id` argument is a request, not a permission.
- `db.limit_access` defaults to everyone for local code such as startup and tests. A new caller that
  is not the HTTP API must set its own limit first.
- A missing record and someone else's record both answer 404, never 403.
- Unscoped reads and writes are explicit at the call site. There is no fallback to a first profile.

## 5. Storage and upgrades

Nine tables: `people`, `allergies`, `medications`, `lab_results`, `health_entries`, `appointments`,
`reminders`, `wearable_records`, `conditions`.

- `backend/models.py` is the only definition of the schema. `db.TABLE_COLUMNS` comes from it.
- Columns are typed, with `CHECK` constraints. Portable types only, so SQLite and PostgreSQL both work.
- A value its column cannot hold ("sometime last year") is kept verbatim in `unreadable_values` and
  put back on every read (`backend/typed_values.py`). It stays until that field is written again. Pages
  see it tidied: "20260428" reads as 2026-04-28, and bytes read as text.
- Deleting a person deletes their records (`ON DELETE CASCADE`). Deleted ids are not reused.
- Writes take the lock up front. A busy database raises `DatabaseBusyError` after one second.
- Never open a second connection inside `db.write_transaction`. Nesting it raises.
- `conditions` has no status column: nothing here could keep it current.
- `allergies.severity` is free text. `health_entries.severity` is 1 to 10. Do not merge them.
- `wearable_records.timestamp` is the source's text. It has no `updated_at`.
- `created_at` and `updated_at` are local time with no zone.

**Upgrades** run in `db.init_db` at startup, on SQLite files. `backend/upgrade.py` takes the write
lock, copies the file to `backups/` beside it, runs Alembic, and checks every record against the
copy, all in one transaction. A failure, crash or full disk leaves the file as it was. A file from a
newer app is refused. A new revision carries its own frozen copy of the schema it creates.

## 6. The web client

- Addresses are `#/<person id>/<page>`, or `#/family` and `#/settings`.
- **One page for every record type.** `RECORD_TYPES` in `backend/records.py` is served at
  `GET /api/record-types`. `RecordPage` and `RecordForm` draw lists, filters and forms from it.
  Every table sorts by any column. Health timeline opens with notes, visits, results and medicines on one picture and tells the chosen month in words. Wearables opens with each kind of reading, its change in words and a small chart, and adds averages, which never mix units. Labs and wearables add a trend chart, tracked conditions add an overview above, and reminders add
  "Mark complete" and "Dismiss".
- Filters run in the browser. A record whose date cannot be read stays in a date filter.
- An edit sends only the changed fields.
- Each problem in a refused form appears beside its field.
- Flags show only what the source gave. What stands out comes from the rules in `docs/body_map_prd.md`.
- The 3D body loads apart from the page, and the flat figure takes its place without WebGL: `docs/body_map_implementation_notes.md`.
- Server and AI text is drawn as Markdown with links and images turned into plain words.
- **How a lock clears the screen.** Any 423 reloads the profile list, and a locked profile's page is
  replaced by the password form. While a protected profile is open, the client also asks again each
  minute that it is in use, and once after 15 quiet minutes. Changing person remounts the page.
- Conversations live in the window's memory, one per person (`KeepTalks` in `people.tsx`), so an answer still arrives after
  leaving the page. Locking a profile, replacing the records or closing the window drops them.

## 7. Starting it

`start.command` makes `.venv`, installs the pinned packages and builds the pages, each only when something changed.
It then runs `backend/local.py`, which listens on a free port on `127.0.0.1` and opens an address holding a random
token. That address works once: it gives the browser an `HttpOnly`, `SameSite=Strict` cookie and forgets the token.
Every other program and browser gets 403.

`data/` is made readable by this user only, and so are the record file and its backups.

## 8. Hosted demo

`PHR_DEMO=1`, or any Vercel host, turns it on (`backend/config.py`). The sample family from
`sample_test_data.json` is written to a temporary file and opened read-only. No real database path is
resolved. Every write answers 403 except insights, chat and `POST /api/try`, which store nothing. Chat takes only the
example questions. Its answers are recorded in `demo_data/recorded_ai.json`, one set per person, and no
provider is called. `backend/demo.py` moves every date in both files to today when the server starts,
so the next appointment is always days away. The raw replies are
stored, and the check runs again each time one is shown.

A visitor can change records. Their tab keeps the changes (`web/src/api/tryout.ts`) and sends them with every request to
`/api/try` (`backend/tryout.py`). That copies the demo into memory, repeats the changes there, answers, and drops the copy.
Only records can be changed, at most 30 times. No storage is shared between visitors, so Vercel's separate servers do not matter.

`vercel.json` defines the two services. `.vercelignore` is an allowlist of what may be uploaded. A
test fails when the API imports a module that is not on it.

## 9. AI

`ai_config.complete` asks Ollama on this computer. It refuses any other address, ignores proxies, follows no
redirects and skips Ollama's cloud models. `scripts/check_project.py` fails the build if an online provider or a key
appears in the code, and a lint rule stops any other file from opening a connection. See ADR-0005.

`ai_chat.records_of` turns each row into a `Record`: a name, its facts, its date, and a warning for anything a reader
must not miss, such as a source flag or a stopped medicine. The model sees those records and nothing else.

`ai_safety.Gate` works on one sentence at a time:

1. Names, values, dates, flags and other facts are found and replaced by slots.
2. What is left must fit one of the shapes in `_grammar_of`. A word that is not in them refuses the sentence.
3. Every slot must belong to the same record. Without a date, the newest result is meant.
4. Lists and counts must be complete, comparisons must be right, and a shared date or dose must fit every record named.
5. A missing warning is added in brackets.

`scripts/record_demo_answers.py` records replies for the demo and shows how many sentences were left out.

## 10. Failure modes

| What happens | What the user sees |
|---|---|
| Records or a page fail to load | "could not be loaded. This does not mean there are none", with Try again |
| Server unreachable | "The app could not be reached" |
| Profile locked (423) | The password form |
| Invalid form (422) | A message beside each field; typed values are kept |
| Database refuses a record (422) | "The database refused this record" |
| Database busy (503) | "The database is busy. Try again." |
| Bad import file (422) | "Nothing was imported", with the reason; the file stays chosen |
| No local model, or it fails | An answer the app wrote from the records, and what to do about the model |
| Nothing the model wrote can be proved | The same |
| Unexpected server error, including `AccessDenied` | "Something went wrong. Nothing was changed." |
| Upgrade fails | The app does not start and says why; the file is unchanged |

## 11. Checks

```bash
./scripts/verify.sh                        # everything below, side by side
./scripts/verify.sh tests/test_access.py   # the linters and the named tests
./scripts/check_start.sh                   # start the app as a person would
npm run --prefix web walkthrough           # use the real app in Chrome; add -- FOLDER to choose where pictures go
.venv/bin/python -m scripts.explore        # click at random for a minute; --time 5m for longer; build the pages first
npm run --prefix web api:types             # after an API change
./scripts/lock.sh                          # after a package change; --upgrade for newer versions
```

| Check | Stops |
|---|---|
| Ruff, every rule but a short list, and its formatter | Most Python mistakes, outside connections |
| ty, vulture | Wrong types, unused code |
| `scripts/check_project.py` | Comments, "later" notes, secrets, private paths, online AI, unknown hosts, unclosed databases, committed records, docs that name missing files, colors written outside the shared stylesheet |
| ShellCheck, actionlint | Mistakes in scripts and workflows |
| `scripts/lock.sh --check`, pip-audit, npm audit | Unpinned or vulnerable packages |
| tsc, Oxlint, Knip | Wrong types, hook and accessibility mistakes, unused exports |
| pytest on SQLite and PostgreSQL, Python 3.12 and 3.14, any warning is a failure | Broken behavior |
| Vitest, a Vite build, `scripts/export_openapi.py --check` | Broken pages, a stale API description |
| `scripts/check_demo.py` | A broken or unprotected live demo, a page whose own files are missing, or the Streamlit demo being down |
| `scripts/prove.py` | A promise in `docs/promises.toml` whose tests do not notice when the app is broken on purpose, and changed lines whose small random breaks go unnoticed |
| `scripts/guard.py` | An existing test, or anything tests share, that was removed, edited or switched off without a reason, and an app change that names no promise. CI runs main's copy of it. `.github/workflows/guard.yml` would also start it from main, where the change cannot edit the workflow, but GitHub blocks `pull_request_target` in public repositories until the owner allows that file in the repository's Actions event policy |
| `web/walkthrough.mjs` | A page that crashes, overflows a phone, shows someone else's records or a locked profile, a lossy backup, any request to another computer, a control without a name for a screen reader, or headings out of order |
| `tests/test_made_up_records.py` (Hypothesis) | A record nobody thought of that breaks a page, leaks to another person, changes when saved again, is lost from a backup or the emergency card, and a refused file that changes something. The same made-up cases on every change; 400 new ones per test every night |
| `scripts/explore.py` and `web/explore.ts` (Bombadil) | Random clicking, typing and resizing that reaches a crash, a page wider than the screen, another person's record, broken words, or a page that never finishes loading. Three minutes after every merge, before the demo may deploy, and fifteen every night. Each run must also notice faults planted in a copy of the app and reach enough pages, so a clicker that sees nothing cannot pass |

What the random checks find is fixed together with an ordinary test that repeats it, since the next run may not.

A mistake that got through becomes a check here. Tests use temporary databases; a guard in `conftest.py` fails any
test that opens the real one. `scripts/deploy_demo.sh` deploys only what is on main and passed on GitHub, to the right
project, together with its proof page, and then checks it. `.github/workflows/live.yml` checks the live demos and runs the long random checks every day.

`scripts/proof_page.py` writes the proof page from what the other CI jobs left behind. A job that failed, was skipped,
or left results about another version makes the page say "Do not trust this version yet", and CI fails. The breaks are
chosen from the code's own fingerprint, so the same code always gets the same ones. Once a week 300 breaks are made
across all the code, not only what changed.

A planned break counts as noticed only when the failure is in the test itself: a crash or a hang in the app proves
nothing. The tests must pass again afterwards, and may not read the code they test. Every test written in
the files must run and pass, so one that is switched off in any way stops the change.

What this cannot show: a promise nobody wrote down, a reason that is untrue, or a break no test and no promise covers.

## 12. Changing it

- A new field: `backend/models.py`, an Alembic revision, and `RECORD_TYPES`.
- A new record type also needs the `Table` list and validator map in `backend/records.py`,
  `validation.py`, `imports_exports.BACKUP_VALIDATORS`, `web/src/pages/index.ts`, and a decision
  about FHIR.
- `validation.py` is the one rule layer. It returns messages and never raises, so imports can report
  rows and routes can answer 422.
- New AI text must go through `ai_safety.Gate`, with an answer the app writes as the fallback.
- Test any profile-scoped change with two profiles (`tests/AGENTS.md`).

## 13. Known limits

- No accounts, no encryption at rest, no audit log, no sync.
- Database files, backups and exports are plain files.
- The development server has no launch token, so other programs on the computer can call it.
- Sessions live in one server process.
- PostgreSQL is for proving portability. Only SQLite files are upgraded.
- `ai_safety` covers English only and reads language, so it lowers risk and is not a guarantee.
