# Migration Map

**Finished.** All seven steps are done: documentation, audit, walking skeleton, profile isolation,
one record workflow, the other record types, then imports, body map, analytics and AI. The Streamlit
app is deleted. See `docs/current_system.md`, and `docs/target_architecture.md` for what changed from
the plan.

## Where each old screen went

Checked against the last Streamlit version (tag `streamlit-final`) on 2027-01-01.

| Old app | Now |
|---|---|
| Dashboard: counts, sections, condition preview | Home: body, counts, conditions with their main measurement, to do, flags, changes, recent days |
| Tracked conditions: trends, medicine timeline, first and latest, flag history, cadence, variability, severity, other conditions, linked records | Tracked conditions, all of it. Every chart says what it shows and reads out the point under a finger or pointer |
| Body map | Home and Body map, in 3D, by part or by system |
| Medications, allergies, labs, timeline, appointments, reminders, wearables: add, edit, delete, filter, complete, dismiss | The same pages under All records; also Results, Medicines and Visits |
| Provider summary with its choices, emergency snapshot | The same, plus the visit folder and the emergency card |
| Insights with "include" boxes and dates | Health insights: choose one topic or several, with dates |
| AI chat, AI report with consent | Ask the records, and an AI report. The model runs on this computer, so no health data is sent away |
| API key form and key test | Gone on purpose. A local model needs no key |
| CSV, FHIR and backup, samples, clear before restore | Import and export, plus hospital files and Apple Health |
| Profiles, passwords, hints, lock | Manage profiles |
| Demo mode switch | The public demo. Changes a visitor makes stay in their tab, as they stayed in the session before |

## Deferred decisions and their triggers

| Decision | Trigger that forces it |
|---|---|
| Moving real data to PostgreSQL | First multi-tenant user, or observed write contention |
| Sync transport | A provider needing to pull from the patient (ADR-0004) |
| EHR read (SMART on FHIR, US Core) | Per-vendor app registration |
| EHR write-back | A vendor that supports it |
| Encryption at rest, key management | Before real user data leaves a developer machine |
| Audit logs | Was due with profile isolation and was not built. Due before the first sharing feature |
| Consent records | With the first sharing feature |
| Mobile: responsive or native | The web client has a narrow layout; native is undecided |
| HIPAA scope, single or multi-tenant | Product decisions |
