# Family Health Record

A private record of a family's health, kept on your own computer: medications, allergies, labs, symptoms,
appointments, reminders, home readings and the conditions someone has been told about. It turns them into
charts, a summary to bring to a visit, and a one-page emergency snapshot.

**[Try the demo](https://phr-demo-alpha.vercel.app)**. It shows a fictional family and cannot save anything.

![The dashboard for a fictional person](docs/images/dashboard.png)

## Before you use it

- **It is not medical care.** It is for personal organization and education. It is not a medical device, does
  not diagnose, and is not for emergencies. For urgent symptoms, call your local emergency number.
- **It is a prototype.** Records are not encrypted on disk. A profile password keeps someone at your computer
  out of a profile; it does not protect the file. Look after the project folder and any exported backup.
- **Keep your own records only in a copy you run yourself.** The hosted demo has nowhere to store them.

## What it does

- Several family profiles, each with an optional password that locks again after 15 quiet minutes.
- One page for each kind of record, with search, filters, and forms that keep whatever was already written.
- Charts of labs and home readings. Color and shape show the flag the lab gave. The app never grades a number.
- Tracked conditions with the records commonly kept for them, attributed to whoever reported them. They are
  never detected from records, and the app never claims that one is current.
- A body map that gathers records by body part, keeping older flagged results in view beside newer ones.
- A provider summary and an emergency snapshot to print or download.
- Imports from CSV, FHIR R4 and R5 bundles and JSON backups, and exports to FHIR and JSON.
- A rule-based insights report that needs no account and sends nothing anywhere.
- Optional AI reports and chat through Zhipu AI, only with your own key and only after you agree each time you
  open the page.

## Install and run

You need Python 3.12 or newer, and Node 24.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm ci --prefix web
npm ci --prefix desktop
```

Open the app in its own window:

```bash
npm start --prefix desktop
```

On a Mac you can also build a double-click app that carries its own Python (needs
[uv](https://docs.astral.sh/uv/)). It lands in `desktop/build` and is not signed.

```bash
npm run package --prefix desktop
```

A run from this folder keeps its records in `data/phr.db`. The built app keeps them in
`~/Library/Application Support/Family Health Record/phr.db`. To move between the two, export a JSON backup
from one and restore it in the other.

When a newer version needs a different database layout, the app first copies the file to a `backups` folder
beside it, converts everything in one step, and keeps the result only after checking that every record
survived. To go back, close the app and replace `phr.db` with the backup.

### Working on it

Run the API and the web client separately, and open the address the second one prints:

```bash
.venv/bin/uvicorn backend.asgi:app --reload
```

```bash
npm run dev --prefix web
```

Run every check that CI runs, side by side:

```bash
./scripts/verify.sh
```

Give it test names for a quick run: `./scripts/verify.sh tests/test_access.py`. The PostgreSQL run needs Docker
and is skipped without it. The desktop window has its own test: `npm test --prefix desktop`.

[docs/current_system.md](docs/current_system.md) explains how the pieces fit together.

### Settings

| Variable | What it does |
| --- | --- |
| `PHR_DB_PATH` | Uses another record file |
| `PHR_DEMO=1` | Serves the fictional family read-only, with recorded AI answers, and never opens a real record file |

## Passwords

A profile password is hashed with PBKDF2 and a random salt, and never stored as typed. While a profile is
locked, the server refuses every request for its records, and the storage layer refuses again underneath it.
Setting a new password locks the profile everywhere it was open. **A forgotten password cannot be recovered.**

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


## Backups and imports

A JSON backup holds every record. Restoring one can add to what is there or replace it.

Every import is **all or nothing**. A failure partway leaves everything exactly as it was, including when you
chose to replace what was there. The page then says what arrived and what was skipped. A finished import clears
the chosen file so it cannot run twice, and a failed one keeps it so you can try again.

## FHIR Interoperability

The Import and export page reads and writes HL7 FHIR JSON Bundles, in R4 and R5.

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
page populated. Import it from the Import and export page and **leave "Replace everything already here" unticked**,
and it adds a new profile beside whatever is already there.

Regenerate it with:

```bash
.venv/bin/python scripts/build_demo_bundle.py
```

The script is the source of truth; do not hand-edit the JSON. Every lab flag in it is computed from
that row's own reference range, and every record name is taken from
`condition_config.CONDITION_RECORD_MAPPINGS`, so the flags cannot contradict their values and the
condition links cannot silently miss.


## AI reports and chat

Both are optional and off until you add a Zhipu AI key. On a Mac, save it under AI settings, which puts it in
your Keychain. Anywhere else, set it before starting the app:

```bash
export ZAI_API_KEY="your-key"
```

- **Nothing is sent until you tick the box and press the button.** The box starts empty each time.
- **Only the open profile is sent**, as a short packet: up to 1,200 bytes for a report and about 6,000 for a
  chat message. It never includes another family member.
- **Chats are not saved.** They are gone when you leave the page.
- If a report cannot be made, you get the rule-based one with a note saying why.

`ZHIPU_MODEL` and `ZHIPU_FALLBACK_MODELS` choose the report models, and `ZHIPU_CHAT_MODEL` and
`ZHIPU_CHAT_FALLBACK_MODELS` the chat models. "Test the key" on the settings page sends only the words "Reply
with OK."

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

## Limits

- One computer, one household. There is no sign-in for remote use, sync, sharing or audit log.
- No encryption on disk.
- No live connection to a health system, watch or phone. Bring data in as files.
- FHIR files carry plain text where a record has no clinical code, so some systems may not accept them.
