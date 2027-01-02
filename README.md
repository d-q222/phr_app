# Family Health Record

A private record of a family's health, kept on your own computer: medications, allergies, labs, symptoms,
appointments, reminders, home readings and the conditions someone has been told about. It turns them into
a folder to take to the next visit, charts, and a one-page emergency card.

**[Try the demo](https://phr-demo-alpha.vercel.app)**. It shows a fictional family. You can try adding or changing a
record: only you see it, until you reload the page.
The first version, in Streamlit, [is still up too](https://archmerephr.streamlit.app).

![Home for a fictional person: a body to turn, a list of body systems, and what in the records is worth raising with a doctor](docs/images/home.png)

## Before you use it

- **It is not medical care.** It is for personal organization and education. It is not a medical device, does
  not diagnose, and is not for emergencies. For urgent symptoms, call your local emergency number.
- **It is a prototype.** Records are not encrypted on disk. A profile password keeps someone at your computer
  out of a profile; it does not protect the file. Look after the project folder and any exported backup.
- **Keep your own records only in a copy you run yourself.** The hosted demo has nowhere to store them.

## What it does

- A 3D body on the first page. Turn it, pick a system or an organ, and see what is recorded there, what each test
  measures, the lab's own range and which way the numbers are going.
- Things worth raising with a doctor, found by fixed rules, each with a question to ask. They are not a diagnosis.
- A Stay healthy page: what official guidelines advise on movement, sleep, food and checkups at the person's age, their own
  readings beside it, and small steps that go on the to-do list.
- A folder for the next visit: tick what to take, write what to ask or pick a question from the records, and print it.
- One test at a time, with a slider that shows what was known on any date and what else was recorded around then.
- An emergency card one click away on every page.
- Several family profiles, each with an optional password, set when the profile is made or later, that locks again
  after 15 quiet minutes.
- One page for each kind of record, with search, filters, and forms that keep whatever was already written.
- Charts of labs and home readings. Color and shape show the flag the lab gave. The app never grades a number.
- Tracked conditions with the records commonly kept for them, attributed to whoever reported them. They are
  never detected from records, and the app never claims that one is current.
- A provider summary to print or download, with the patient's questions and what the lab flagged first. It says what it
  leaves out. An emergency snapshot on one page.
- Bright colors, or dark ones if you choose them at the foot of a page. Every page fits a phone.
- Imports from patient portals (C-CDA summaries, FHIR files, SMART Health Cards), Apple Health exports, CSV, FHIR R4 and R5 bundles and JSON backups, and exports to FHIR and JSON.
- Health insights: eight reports the app writes itself, such as lab results, medicines or the next visit.
- Questions and reports answered from the records, by a free AI model on your own computer or, without one, by
  the app itself. Nothing is sent anywhere and there is no key or account.

## Install and run

You need Python 3.12 or newer, and Node 24. On a Mac, double-click `start.command`, or run it anywhere else:

```bash
./start.command
```

The first start installs what the app needs, which takes a minute or two. After that it opens in your browser in
about a second. Only the browser it opened can use it, and it stops when you close its window.

Records are kept in `data/phr.db`, readable only by your own account. To move them to another computer, export a
JSON backup and restore it there.

When a newer version needs a different database layout, the app first copies the file to a `backups` folder
beside it, converts everything in one step, and keeps the result only after checking that every record
survived. To go back, close the app and replace `phr.db` with the backup.

### Working on it

Install the developer tools, then run the API and the web client separately, and open the address the second one prints:

```bash
python3.12 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
npm ci --prefix web
```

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

Give it test names for a quick run: `./scripts/verify.sh tests/test_access.py`. CI also runs the tests on
PostgreSQL. `./scripts/check_start.sh` starts the app as a person would and checks who can open it.
`npm run --prefix web walkthrough` then uses it in Chrome with the fictional family: every page, a new record, a
backup and restore, a password and a restart. It keeps a picture of each page and never touches your own records.
Packages are pinned: change them in `pyproject.toml`, then run `./scripts/lock.sh`.

[docs/current_system.md](docs/current_system.md) explains how the pieces fit together.

### Checking the work without reading the code

[The proof page](https://phr-demo-alpha.vercel.app/proof.html) says in plain words what the app promises, whether each
promise held up on the version that is live, which checks were changed and why, and what nobody has checked. GitHub
writes it after running everything itself. For each promise it breaks the app on purpose, in a copy, and the promise
holds up only if its tests notice. `docs/promises.toml` is the list. No version is deployed without its page.

To run the same thing here:

```bash
.venv/bin/python scripts/prove.py
```

### Settings

| Variable | What it does |
| --- | --- |
| `PHR_DB_PATH` | Uses another record file |
| `PHR_DEMO=1` | Serves the fictional family, with recorded AI answers. Changes stay in the visitor's browser tab. Never opens a real record file |
| `PHR_AI_MODEL` | Uses this Ollama model instead of the first one the app knows |
| `PHR_OLLAMA_URL` | Uses Ollama at another address on this computer. Any other address is refused |
| `PHR_OPEN_BROWSER=0` | Prints the address instead of opening it |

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


## Lab reports

Under **Import and export**, **Read a lab report**, choose the PDF from your lab, or paste the text of the report. The app
shows each result beside the line it came from, and saves only the ones you leave ticked. The PDF is read on this computer
and is not kept.

- It reads reports that print each test on its own line with a unit, a range or a flag, as Quest and Labcorp do.
- Common tests get one name, such as LDL Cholesterol, so that results from two labs line up. The lab's name is kept in the notes.
- A line it does not fully understand is listed as not read. It never guesses.
- A small mark beside a number, such as a footnote, never becomes part of the number. That line is listed as not read.
- A scan or a photo in a PDF cannot be read, and the app names the pages it could not fully read.
- A PDF that needs a password cannot be opened. Print it to a new PDF and choose that one.
- A name printed on two lines can be cut short, so compare each result with the report.
- It keeps the lab's own flag and range, and adds none of its own.
- A report with someone else's birth date is refused. If the report does not say whose it is, you are asked to check.
- It was built from published layouts and made-up reports, not yet from a real one.

## Hospital and clinic records

Download your record from a patient portal and choose it on the Import and export page, for the open profile. The app
reads a C-CDA summary (XML), a FHIR file (JSON), a SMART Health Card, or a zip holding any of these, up to 100 MB.

- It keeps results with the lab's own range and flag, vital signs, medicines, allergies, problems, vaccines,
  procedures, written report conclusions and visits. It lists every section and record it did not keep.
- A file with another birth date than the profile's is refused. Without a birth date on both sides, the page shows the
  name in the file so that you can check.
- Common tests get one name, such as LDL Cholesterol, so that results from two labs line up. The source's own name is kept in
  the notes.
- What the source denies, cancels or takes back is never saved. "No known allergies" is mentioned, not kept as an allergy.
  Importing the same file again adds nothing.
- One file must be about one person. A zip that mixes people is refused, and so is a file for another name when the birth
  dates cannot be compared.
- The signature on a health card is not checked, because that needs the internet.

This was built from the published formats and examples. No real patient's export has been tried yet.

## Apple Health import

On the iPhone, open Health, tap your picture, then Export All Health Data. The server reads that `export.zip`, or the
`export.xml` inside it, up to 100 MB, into the open profile. It keeps:

- Steps and active minutes: each day's total from the one device that counted most.
- Sleep: hours asleep, given to the day the night ended. Sleeps less than three hours apart count as one night.
- Resting heart rate, heart rate variability and oxygen saturation: each day's average.
- Weight: the last of each day. Blood pressure: every measurement.
- Hospital records (FHIR R4) of the kinds listed under FHIR below. Check that they belong to the open profile: the app
  cannot tell whose export it is.

Importing again adds only what is new. A day whose number changed is replaced, except that a day's steps and
active minutes only go up and a weight is replaced only by a later one, so an older export cannot undo a newer one.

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
- `MedicationRequest`, `Immunization`, `Procedure`, `DiagnosticReport` with a conclusion, `Encounter` and vital signs (**import only**)

Exports include human-readable text fields where local records do not have clinical terminology codes. Some EHRs may require additional implementation-guide profiles, OAuth/SMART authorization, or coded vocabularies before accepting imported data.

### Why Condition import is supported but export is not

A FHIR `Condition` expects a `clinicalStatus` (active/resolved) and a `verificationStatus`
(confirmed). This app stores neither, so emitting one would write an unfounded clinical claim into a
file other software reads as fact. Importing is the mirror image: the Bundle supplies a status and
the app simply does not store it, because there is no column for it. Dropping a field you cannot
represent is not an overclaim; inventing one is. When the source gives an end date, the notes say so.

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


## AI answers

The AI runs on your own computer through [Ollama](https://ollama.com), which is free. There is no key, no account
and no online provider, and the app refuses any address that is not this computer. Install Ollama, then get one
of these models:

```bash
ollama pull gemma4:12b
```

```bash
ollama pull qwen3:4b-instruct-2507-q4_K_M
```

The first writes better answers and needs about 8 GB of free memory. The second is for smaller computers. Without
either, every question still gets an answer, written by the app from the records.

- **Only the open profile is used.** It never includes another family member.
- **Chats are not saved.** They are gone when you leave the page.
- **Each answer says who wrote it**, links the records it used, and says how many sentences were left out.

### The check on AI answers

`ai_safety.py` does not look for bad sentences. It shows a sentence only when it can prove it: the whole sentence
must have one of a small set of shapes, and every name, value, date, flag and status in it must belong to the same
record. Everything else is left out. So the model may say what a record holds, compare two results, count records
and suggest questions for a clinician. It cannot diagnose, advise, reassure, explain a cause or say that something
was never recorded. A source flag or a stopped medicine that a sentence leaves out is added back in brackets.

If nothing the model wrote can be proved, the app writes the answer itself. A question that sounds like an
emergency gets the emergency line first, and a question only a clinician can answer says so first.

Four rounds of deliberate attacks were run against it while it was built. Every sentence that got through is now a
test. It still reads language, so it lowers risk and is not a guarantee, and it only covers English.

## Limits

- One computer, one household. There is no sign-in for remote use, sync, sharing or audit log.
- No encryption on disk.
- No live connection to a health system, watch or phone. Bring data in as files.
- FHIR files carry plain text where a record has no clinical code, so some systems may not accept them.

## Credits

The body is made from two free anatomy sets. Their shapes were joined, simplified and smoothed for this app, and a few
small organs were drawn for it.

- BodyParts3D, © The Database Center for Life Science, licensed under CC Attribution 4.0 International.
- Browne, Kristen, and Heidi Schlehlein. 2024. "3D Reference Organ for Lung, Male v1.4."
  https://doi.org/10.48539/HBM532.KLZD.394. Accessed January 1, 2027. CC BY 4.0.
