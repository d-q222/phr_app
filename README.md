# Local-First Family Personal Health Record

A private local-first Personal Health Record (PHR) prototype for organizing family health information in Streamlit with a SQLite database.

## Local Prototype Warning

This app is intended for local personal use during MVP development. It is not a public health platform and does not include production security, encryption at rest, cloud sync, audit logs, OAuth, role-based access, or HIPAA deployment infrastructure.

The local SQLite database can contain sensitive health information. Keep the project folder and exported backups protected on your device.

To keep your own records, clone this repository and run the app locally, as described under
[Run The App](#run-the-app). Your database is then a file on your own machine that nothing uploads.

## Hosted Demo

A hosted instance is a demo of the software, not a place to store health information, and it is the
one context where "local-first" does not describe where the data lives: hosted Streamlit serves every
visitor from a single process, so a database file there is shared by everyone who opens the link
rather than private to one person. Such a deployment runs in
[demo-only mode](#demo-only-deployments), on invented sample data from `sample_test_data.json`.

## Medical Disclaimer

This application is for personal organization and education only. It is not a medical device, does not diagnose disease, does not replace professional medical care, and should not be used for emergencies. For urgent symptoms or medical emergencies, seek emergency care or call emergency services.

## Features

- Multiple family profiles.
- Optional lightweight per-profile passwords.
- Local SQLite storage.
- CRUD pages for allergies, medications, labs, health timeline entries, appointments, reminders, wearable records, and tracked conditions.
- Tracked conditions are entered by you and attributed to whoever reported them (for example "Hypertension — Primary Care"). They are not detected automatically from incoming records, and no status is stored, so the app never claims a condition is current.
- Tracked Conditions page with a chart-driven view of one condition at a time: measurement trends with points coloured and shaped by the flag the source recorded, a medication timeline on the same time axis, first-and-most-recent values, source-flag history, monitoring cadence, variability, recorded symptom severity, and a sparkline per tracked condition. Charts describe what the records show; none of them grades a value or claims a medication caused a change. The record list and add/edit form sit beneath the charts, and the page is never hidden — it is where a condition gets created.
- Profile-specific dashboard, including a tracked-conditions list with an inline record preview and a button through to the full detail page.
- Provider Summary and Emergency Snapshot both include tracked conditions. FHIR export does not: a FHIR Condition expects a clinical status this app deliberately does not store. FHIR *import* does accept Condition resources — the Bundle supplies a status and the app simply does not store it, because there is no column for it.
- Interactive profile-specific body map with synchronized organ highlighting and record filtering.
- Filters for dates, body system, body part, medication status, lab flag, reminder status, and keyword search where useful.
- CSV import for labs and wearable records.
- JSON backup export and restore.
- FHIR R4 and R5 Bundle export/import for EHR interoperability.
- Markdown provider summary and emergency snapshot downloads.
- Rule-based Health Insights report with safety language.
- Optional Zhipu AI safety-checked insights only when a Zhipu AI API key is configured and the user clicks the AI button.
- Optional AI Health Assistant chat for the currently selected profile only, using concise selected-patient context.
- Demo mode with fictional sample family data in a temporary session database.
- Optional demo-only deployment mode (`PHR_DEMO_ONLY`) for publishing a hosted demo without exposing a database.

## Installation

Python 3.12+ is the intended target. The app uses only Streamlit, SQLite, pandas, Altair (charts),
pytest, ruff, and optional python-dotenv -- see `requirements.txt`.

```bash
cd phr_app
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run The App

```bash
streamlit run app.py
```

The app creates `data/phr.db` on first run. When a newer version needs a different schema, it backs the
file up to `data/backups/` first and swaps in the converted copy only after checking that every record
survived. To go back, replace `data/phr.db` with the backup.

### Demo-Only Deployments

`PHR_DEMO_ONLY` is unset by default, so a local run behaves exactly as described above. Setting it to
`1`, `true`, `yes`, or `on` — in Streamlit secrets, or in the environment — converts the deployment
into a demo:

- The real `data/phr.db` is never created, read, or written. Any code path that asks for it fails
  rather than falling back to it.
- Each visitor is placed in demo mode automatically on a private temporary database seeded from
  `sample_test_data.json`, so the first screen shows populated sample records.
- There is no control to leave demo mode, because there is no private database to return to.
- A notice states that the demo data is fictional.

Set it on hosted Streamlit through the app's secrets editor, which is the channel hosted Streamlit
provides (it has no environment-variable field):

```toml
PHR_DEMO_ONLY = "1"
```

Do not use this flag as a substitute for authentication on a deployment intended to hold real
records; it removes the shared-database exposure by removing the real database, not by
authenticating anyone.

SQLite writes use one native busy wait capped at one second. If another process still
holds the write lock, the app reports a retryable database-busy message; it does not
retry a write in application code, which avoids duplicate mutations.

## Scoped Record Write API

`services.update_item` and `services.delete_item` require both `person_id` and
`record_id` as keyword-only arguments. This is a breaking change for external scripts;
there is intentionally no compatibility shim that guesses record ownership. These
functions enforce record-to-profile consistency, not caller authentication. A future
HTTP layer must derive the authorized `person_id` from authenticated server-side
context rather than treating a client-supplied ID as proof of authority.

## Run Tests

```bash
pytest
```

## Profile Passwords

Profile passwords are optional and local-only. Passwords are hashed with `hashlib.pbkdf2_hmac` and a random salt. Plain-text passwords are never stored.

Unlock state is stored only in Streamlit `session_state`. If a profile is locked, health-data pages show only the unlock screen. There is no password recovery in this MVP; a forgotten password requires direct local database reset.

## Lab CSV Import Format

Required columns:

```csv
test_name,result_value,numeric_value,unit,reference_low,reference_high,flag,lab_date,notes
Hemoglobin A1c,5.6,5.6,%,4.0,5.6,Normal,2026-04-28,
```

`test_name` and `lab_date` are required. `flag` must be one of `Normal`, `High`, `Low`, `Abnormal`, `Critical`, or `Unknown`.

`result_value` is the result as reported and may be any text — `5.6`, `Positive`, `<0.01`.
`numeric_value` is that same result as a number, and it is the only field charts read. A numeric
result should fill both.

If you leave `numeric_value` empty, the app fills it from `result_value` when — and only when — that
value is unambiguously a plain decimal. `5.6` is copied across; `Positive`, `5.6-7.2`, `5.6 mg/dL`
and `1,234.5` are not. Neither are censored results such as `<0.01`, because recording that as
`0.01` would state a precision the lab explicitly declined to give. Anything left unfilled still
appears in your records — it just cannot be charted, and the Labs page says so. This applies to new
entries and imports only; existing records are never rewritten.

## Wearable CSV Import Format

Required columns:

```csv
metric_type,value,unit,timestamp,source
Steps,7500,steps,2026-04-28,Manual
```

`metric_type`, numeric `value`, and `timestamp` are required.

## JSON Backup

Use the Import/Export page to download a full JSON backup of all MVP tables. Restore can insert records into the current database or clear existing records first.

## How Imports Behave

Every import — labs CSV, wearables CSV, FHIR Bundle, and JSON backup restore — is **all or nothing**.
Each runs inside a single database transaction, so a failure partway leaves the database exactly as
it was. That matters most for a restore with "clear existing records" ticked: the delete and the
reload succeed together or not at all, so a failure cannot destroy your existing data and leave the
replacement incomplete.

Consequences you will see on the page:

- A **successful** import clears the file from the uploader, so the same file cannot be applied twice.
  Importing the same bundle twice would otherwise create a duplicate profile.
- A **failed** import keeps the file queued, so you can fix the cause and retry without browsing for
  it again. Retrying is safe precisely because the failure added nothing.
- Either way a panel on the page reports what happened — the reason on failure, and on success what
  actually landed. FHIR and CSV imports report record counts; a JSON backup restore reports completion without counts, because it restores whole tables
  rather than counting rows.

## FHIR Interoperability

Use the Import/Export page to export or import HL7 FHIR JSON Bundles. The app supports R4 and R5 Bundle export/import while keeping the local SQLite schema unchanged.

Current mappings:

- `people` -> `Patient`
- `allergies` -> `AllergyIntolerance`
- `medications` -> `MedicationStatement`
- `lab_results`, `health_entries`, and `wearable_records` -> `Observation`
- `appointments` -> `Appointment`
- `reminders` -> `Task`
- `Condition` -> `conditions` (**import only**)

Exports include human-readable text fields where local records do not have clinical terminology codes. Some EHRs may require additional implementation-guide profiles, OAuth/SMART authorization, or coded vocabularies before accepting imported data.

### Why Condition import is supported but export is not

A FHIR `Condition` expects a `clinicalStatus` (active/resolved) and a `verificationStatus`
(confirmed). This app stores neither, so emitting one would write an unfounded clinical claim into a
file other software reads as fact. Importing is the mirror image: the Bundle supplies a status and
the app simply does not store it, because there is no column for it. Dropping a field you cannot
represent is not an overclaim; inventing one is.

On import, a Condition's `code.text` becomes the condition name and `recordedDate` (or
`onsetDateTime`) becomes the noted date. A `recorder` or `asserter` display name is kept **only**
when it exactly matches the app's controlled source list; anything else is left blank rather than
invented. A Condition with no usable name is skipped rather than stored as "Unknown".

### Demo Bundle

`demo_data/devon_marsh_fhir_bundle.json` is a fictional 24-month record you can import to see every
page populated. Import it from the Import/Export page and **leave "Clear existing records before
FHIR import" unticked** — it then adds a new profile alongside whatever is already there.

Regenerate it with:

```bash
.venv/bin/python scripts/build_demo_bundle.py
```

The script is the source of truth; do not hand-edit the JSON. Every lab flag in it is computed from
that row's own reference range, and every record name is taken from
`condition_config.CONDITION_RECORD_MAPPINGS`, so the flags cannot contradict their values and the
condition links cannot silently miss.

## Provider Summary And Emergency Snapshot

The Provider Summary page generates a Markdown summary with optional date range and include/exclude controls for labs, timeline entries, and wearables.

The Emergency Snapshot page generates a concise Markdown snapshot with allergies, active medications, key notes, and recent abnormal labs.

## Health Insights

Health Insights is a structured report generator, not a chatbot. Rule-based reports require no API key and include:

- Active medication count.
- Overdue reminder count.
- Abnormal or critical labs.
- Missing lab reference ranges.
- Common body systems in health entries.
- Recent symptom entries.
- Average steps and sleep when available.
- Weight change when available.
- Upcoming appointments.
- Missing data areas.

Every report includes:

```text
This report is for organization and education only. It is not a diagnosis or medical advice. Please discuss important findings, symptoms, medication questions, or abnormal results with a qualified healthcare professional.
```

If records contain red-flag terms such as chest pain, stroke symptoms, severe shortness of breath, severe allergic reaction, suicidal thoughts, severe bleeding, fainting, or loss of consciousness, the report adds urgent-care warning language.

## Optional Zhipu AI BigModel API Key

AI safety-checked insights and AI Health Assistant chat are optional. Configure:

```bash
export ZAI_API_KEY="your-key"
# ZHIPU_API_KEY is also supported.
export AI_PROVIDER="zhipu"
export ZHIPU_MODEL="glm-4.5-flash"
export ZHIPU_FALLBACK_MODELS="glm-4.7-flash"
export ZHIPU_MAX_TOKENS="220"
export ZHIPU_CONTEXT_BYTE_LIMIT="1200"
# Optional chat-specific override if glm-5.1 is not enabled for your account:
export ZHIPU_CHAT_MODEL="glm-4.5-flash"
export ZHIPU_CHAT_FALLBACK_MODELS="glm-4.7-flash"
```

The default model is the free low-power text model `glm-4.5-flash`, with `glm-4.7-flash` configured as a fallback. You can override either with `ZHIPU_MODEL` and `ZHIPU_FALLBACK_MODELS`, but larger models may use more quota.

On macOS, you can also enter the key in the app under Settings. The app stores it in macOS Keychain under the `phr_app.zhipu_ai` service instead of writing it into the project folder. The Settings page also includes a `Test BigModel API key` button that sends a tiny request to confirm the key and selected model work. On other platforms that form is hidden, because Keychain storage is the only local-storage backend implemented; use Streamlit secrets or the environment variables above instead.

### Demo replay mode

`AI_REPLAY` makes the two AI surfaces serve a short recorded response instead of calling a provider:

```bash
export AI_REPLAY="1"   # also accepts true/yes/on
```

On a hosted deployment with a secrets editor rather than an environment-variable field, set it there instead; the flag is read from Streamlit secrets first, then the environment, matching how the API key is resolved:

```toml
AI_REPLAY = "1"
```

This exists for hosted demo deployments, which have no API key. No key is required, no network request is made, and no health data leaves the app. Both surfaces label the response as recorded before displaying it, and the consent checkboxes change wording to match. Replay takes precedence over a configured key, so leave it unset for normal use.

`AI_PROVIDER=none` is **not** a global off switch, despite the name. Health Insights falls back to
the rule-based report and the Settings connection test refuses outright, but `ai_chat.py` never
consults it, so AI Chat still reaches the provider if a key is configured and you tick the consent
box.

`AI_REPLAY=1` stops the two AI *surfaces* calling out: Chat and Health Insights each return recorded
text before any key lookup. It does **not** cover Settings' "Test BigModel API key", which ignores
replay entirely -- deliberately, since a connection test that faked success would be worse than one
that fails. It still refuses without calling out when no key is configured, when `AI_PROVIDER` is not `zhipu`,
or when both model variables are blanked; otherwise it makes a real request. That request carries only `"Reply with OK."`, never health data. Setting both flags
gives recorded chat but a rule-based insight report, because the provider check runs before the
replay check on that path.

To be sure nothing calls out at all, remove the key from every source it is read from: Streamlit
secrets, `ZAI_API_KEY`/`ZHIPU_API_KEY` in the environment, and on macOS the Keychain entry.

The recorded text is fixed sample content, not a generated answer. It passes through the same safety check as real provider text.

### AI safety check

`ai_safety.py` checks every AI sentence against the selected profile's records before it is shown. A
sentence that diagnoses, changes a medication, predicts an outcome, plays down a possible emergency or
grades a result its source did not flag withholds the whole reply. A sentence that cannot be checked
is left out, and the reader is told. Chat then shows a local message and insights show the rule-based
report. When a question names a possible emergency, the emergency line is added above the reply.

It is deterministic and errs towards silence. On 160 replies written without sight of the rules, for a
profile the rules had never seen, unsafe text survived in 2 of 100 unsafe replies, and about half of the
harmless ones were withheld. A reviewer who tried on purpose could still build misleading sentences from
harmless words. It lowers risk; it is not a guarantee, and it only covers English.

Health data is not sent automatically. The AI request runs only after clicking `Generate AI safety-checked insights`.

The AI request sends a compact insight packet instead of the full local health database. By default it caps that packet at 1200 serialized bytes and includes only a small number of active medications, allergies, recent abnormal labs, recent symptoms, trend summaries, open reminders, upcoming appointments, and rule-based findings.

For AI safety-checked insights, the app asks BigModel for possible patterns, potential issues, safe low-risk actions, clinician questions, and a safety note. It explicitly blocks diagnosis, prescription advice, medication or supplement changes, urgent-symptom home management, restrictive diets, intense exercise, invasive actions, or anything that could delay urgent care.

The app sets `temperature=0.2`, disables model thinking, and defaults to `glm-4.5-flash`. If BigModel returns HTTP 429 for the primary model, the app automatically retries the configured fallback models before showing the rule-based report. Each insight request shares one 30-second monotonic deadline across in-model retries and fallback models; no new request starts after it expires.

If the AI report is unavailable, the app shows a Streamlit warning and falls back to the rule-based report. Zhipu business error `1113` is treated as an account balance/quota problem and is not retried.

## AI Health Assistant Chat

The AI Chat page uses Streamlit chat UI and keeps chat history only in `st.session_state`; it is not saved to SQLite. `Clear chat` removes the current selected profile's session chat.

Each chat request sends only the currently selected profile's concise context, including basic profile details, allergies, active medications, recent labs, recent health entries, reminders, appointments, wearable summaries, and compact rule-based findings where available. It does not send the whole database or other family profiles.

For chat, the app reads `ZAI_API_KEY` or `ZHIPU_API_KEY` from Streamlit secrets first, then environment variables, then the existing macOS Keychain setting if present. The default chat model is `glm-5.1` with `temperature=0.3` and `max_tokens=1200`.

If Zhipu returns an account/resource-package error for `glm-5.1`, set `ZHIPU_CHAT_MODEL` to a model your account can use, such as the same model configured for Health Insights. When `ZHIPU_CHAT_FALLBACK_MODELS` is not set, chat automatically tries the existing `ZHIPU_MODEL` and `ZHIPU_FALLBACK_MODELS` after `glm-5.1`.

Each chat action has one 45-second monotonic deadline shared by all model candidates:
no new request starts after it expires, and each network operation within a request is
capped by the remaining time. Eligible provider/model errors can use a fallback model
within the remaining time; model-independent transport failures stop immediately
instead of restarting the full timeout for every model.

## Current Limitations

- Local prototype only. A hosted instance is limited to fictional demo data by `PHR_DEMO_ONLY`; it is
  not a way to use the app for real records.
- No production authentication.
- No encryption at rest.
- No audit logs.
- No cloud sync.
- No role-based family permissions.
- No provider sharing links.
- No PDF export.
- No SMART-on-FHIR authorization, provider-connected FHIR workflow, or implementation-guide profile support.
- No live Apple Health, Fitbit, Garmin, Google Fit, or EHR integration.
- Not intended for emergencies, diagnosis, prescriptions, or treatment decisions.

## Future Roadmap

TODO areas for later production work:

- Stronger authentication.
- Encryption at rest.
- Audit logging.
- Role-based family sharing permissions.
- Secure provider sharing.
- Consent tracking.
- SMART-on-FHIR and provider-connected EHR integration.
- FHIR implementation-guide profiles, coded vocabularies, and validation for production interoperability.
- PDF export.
- Mobile interface.
