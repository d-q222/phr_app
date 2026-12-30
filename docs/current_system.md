# Current System

How the app works today. `docs/domain_invariants.md` says what must always hold. `AGENTS.md` sets the
rules for changing it. `docs/CODEBASE_SWEEP.md` is history, kept for its `Open P1` tracker.

## 1. What it is

A family health record kept on one computer. One SQLite file holds every profile. It is a prototype:
not a medical device, not a diagnosis tool, not for emergencies, not ready for HIPAA use.

It runs three ways:

| Way | What runs | Data |
|---|---|---|
| Desktop app | Electron window plus a local API server | A real file |
| Development | `uvicorn backend.asgi:app` plus the Vite dev server | A real file |
| Hosted demo (Vercel) | Static web client plus the API | Fictional records, read-only |

## 2. Layers and owners

| Layer | Files | Owns |
|---|---|---|
| Window | `desktop/main.js` | Starting the server, the launch token, keeping the window on one address |
| Web client | `web/src` (React, TypeScript, Vite) | Pages, forms, charts (`web/src/charts`) |
| Routes | `backend/main.py`, `records.py`, `reports.py`, `transfer.py` | HTTP shape, status codes |
| Access | `backend/access.py` | Sessions, locks, which profile a request may touch |
| Services | `services.py`, `body_map_*.py`, `condition_*.py` | Profile-scoped queries and summaries |
| Rules | `validation.py`, `models.py` | Validation messages, controlled vocabularies |
| Interchange | `imports_exports.py`, `fhir.py` | CSV, JSON backup, FHIR R4 and R5 |
| AI | `insights.py`, `ai_chat.py`, `ai_config.py`, `ai_safety.py` | Context, provider calls, the output check |
| Storage | `db.py`, `backend/models.py` | Connections, allowlisted reads and writes, the schema |
| Upgrades | `backend/upgrade.py`, `backend/migrations/` | Bringing an old file to the current schema |

`db.py` uses SQLAlchemy Core over the tables in `backend/models.py`. Records travel as plain dicts.
Request bodies for records are dicts too, checked against the field list and `validation.py`.

## 3. A request's path

The client calls the API with types generated from the OpenAPI schema (`web/src/api/schema.ts`).
The `guard` middleware in `backend/main.py` runs first:

1. If there is a launch token and the `x-phr-launch` header does not match, answer 403.
2. For a write: refuse it in the demo, and refuse it when `Origin` names another host.
3. Set `db.limit_access(())`, so the request may touch nobody's records.
4. Mark the response `Cache-Control: no-store`.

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

**AI question.** `POST .../chat` needs `consent: true`. `ai_chat.answer_question` builds a packet
from that profile only, trims it to a byte budget, adds at most seven earlier turns, and calls Zhipu.
The reply goes through `ai_safety.review_reply` before it is returned. `POST .../insights` returns
the rule-based report unless `use_ai` and `consent` are both true. The AI report takes the same
check, and falls back to the rule-based one.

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
  Labs and wearables add a trend chart, tracked conditions add an overview above, and reminders add
  "Mark complete" and "Dismiss".
- Filters run in the browser. A record whose date cannot be read stays in a date filter.
- An edit sends only the changed fields.
- Each problem in a refused form appears beside its field.
- Flags and charts show only what the source gave. No number is graded.
- Server and AI text is drawn as Markdown with links and images turned into plain words.
- **How a lock clears the screen.** Any 423 reloads the profile list, and a locked profile's page is
  replaced by the password form. While a protected profile is open, the client also asks again each
  minute that it is in use, and once after 15 quiet minutes. Changing person remounts the page.
- Chat history lives in the Chat page's memory. Leaving the page drops it.

## 7. Desktop app

`desktop/main.js` makes a random token, starts `python -m backend.desktop` (or the bundled
`phr-server`), and writes the token to its standard input. `backend/desktop.py` refuses to start
without one, listens on a free port on `127.0.0.1`, prints the port, serves `web/dist` and the API,
and exits when standard input closes.

The window adds the token to its own requests only, so the page never sees it and other programs on
the computer get 403. It opens no other windows, loads no other address, refuses permissions, clears
storage at each launch (so profiles start locked), and allows one copy at a time.

`desktop/package.sh` builds a Mac app with its own Python. It is not signed. The built app keeps
`phr.db` in its application support folder. A run from the repository uses `data/phr.db`.
`PHR_DB_PATH` overrides both.

## 8. Hosted demo

`PHR_DEMO=1`, or any Vercel host, turns it on (`backend/config.py`). The sample family from
`sample_test_data.json` is written to a temporary file and opened read-only. No real database path is
resolved. Every write answers 403 except insights and chat, which store nothing. Chat takes only the
example questions. Its answers are recorded in `demo_data/recorded_ai.json`, one set per person, and no
provider is called. `backend/demo.py` moves every date in both files to today when the server starts,
so the next appointment is always days away. `tests/test_demo.py` puts each answer through
`ai_safety.review_reply` against that person's records.

`vercel.json` defines the two services. `.vercelignore` is an allowlist of what may be uploaded. A
test fails when the API imports a module that is not on it.

## 9. AI provider

One provider, Zhipu. The key comes from `ZAI_API_KEY`, `ZHIPU_API_KEY` or the macOS Keychain.
`AI_PROVIDER=none` turns AI insights off; it does not affect chat.

`ai_config` builds both requests and `insights.parse_http_error` reads both kinds of error. The two
retry policies differ on purpose. A rate limit moves to the next model. A transport timeout does not.
On account error `1113`, chat tries the next model and insights stops.

`ai_safety` shows a sentence only when its words and figures can be matched to the profile's records
or a small reviewed vocabulary, then rejects unsafe claims. It is a filter, not a guarantee.
The disclaimer is added after the check, never as a reason to pass.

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
| Chat provider fails (502) | The reason; the question stays in the box |
| Insight provider fails or reply is withheld | The rule-based report, with a warning |
| Unexpected server error, including `AccessDenied` | "Something went wrong. Nothing was changed." |
| Upgrade fails, or the server stops | Desktop error box; the file is unchanged by a failed upgrade |

## 11. Checks

```bash
./scripts/verify.sh                        # ruff, compile, pytest, web checks, PostgreSQL if Docker runs
./scripts/verify.sh tests/test_access.py   # ruff and the named tests
npm test --prefix desktop                  # the real window; needs web/dist built
npm run --prefix web api:types             # after an API change
```

The web checks are `tsc`, a Vite build, Vitest, and `scripts/export_openapi.py --check`. CI
(`.github/workflows/verify.yml`) also runs the desktop test. Tests use temporary databases; a guard in
`conftest.py` fails any test that opens the real one.

## 12. Changing it

- A new field: `backend/models.py`, an Alembic revision, and `RECORD_TYPES`.
- A new record type also needs the `Table` list and validator map in `backend/records.py`,
  `validation.py`, `imports_exports.BACKUP_VALIDATORS`, `web/src/pages/index.ts`, and a decision
  about FHIR.
- `validation.py` is the one rule layer. It returns messages and never raises, so imports can report
  rows and routes can answer 422.
- A new AI output path must go through `ai_safety.review_reply` and have a safe fallback.
- Test any profile-scoped change with two profiles (`tests/AGENTS.md`).

## 13. Known limits

- No accounts, no encryption at rest, no audit log, no stored consent record, no sync.
- Database files, backups and exports are plain files.
- The development server has no launch token, so other programs on the computer can call it.
- Sessions live in one server process.
- PostgreSQL is for proving portability. Only SQLite files are upgraded.
- `ai_safety` reads free text, which can always be reworded. See `Open P1` in `AGENTS.md`.
