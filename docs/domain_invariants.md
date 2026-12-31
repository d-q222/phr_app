# PHR Domain Invariants

**Status:** authoritative. **Last verified against the repository:** 2026-08-02 (commit `cb7e055`,
206 tests passing). The AI-fallback and person-scoped-table claims were re-verified 2026-08-24. File and test
names were updated 2026-12-30, after the Streamlit app was removed.

This is the single file the full-stack migration is graded against. It consolidates invariants
previously scattered across `PHR_LEARNING_PROTOCOL_2026-07-28.md` ("PHR invariants"),
`PHR_PROJECT_INSTRUCTIONS_OPTIMIZED_2026-07-28.md` ("PHR invariants"), and `AGENTS.md` §4–5.
Where those disagree in wording, this file controls; where this file is silent, they still apply.

Each invariant below states **what must hold**, **why**, **how it is enforced today**, **which test
proves it**, and **what is not yet enforced**. An invariant with no enforcing test is an aspiration,
not an invariant — those are listed explicitly in §8.

A migrated component is only accepted when the invariants in this file hold in the *new* stack.
Preserving an invariant is not optional work that can be deferred to a later slice.

---

## 1. Person isolation

**One person's data must never appear in another person's view, summary, analytics, AI context,
retrieval result, export, or processing path.** Every operation is scoped to the selected or
authorized person. Never fall back to an implicit "first profile" when a patient reference is
unresolved — fail instead.

*Why:* this is the product. A family health record that can leak one member's data into another's
view has no privacy claim to make, and the failure is invisible to the user it harms.

### Enforced today

| Path | Mechanism | Location |
|---|---|---|
| Reads | `WHERE person_id = ?` appended when `person_id` is not None | `db.list_records` |
| Creates | `person_id` force-set, overriding caller input | `services.create_item` |
| Updates | ownership folded into the write's own `WHERE id = ? AND person_id = ?`; `rowcount != 1` raises | `db._mutation_scope` + `db.update_record` |
| Deletes | same | `db._mutation_scope` + `db.delete_record` |
| Service API | `person_id` and `record_id` are **keyword-only** on `services.update_item`/`delete_item` — they are adjacent ints, so a silent swap would be an isolation failure rather than a visible error | services.py |
| Body map | reads exclusively through `services.list_items`, never `db` directly | `body_map_services.get_records_for_body_part` |
| AI context | packet assembled per person | `ai_chat._patient_context_packet`, `insights.collect_health_context` |
| Demo/real separation | the demo is a deployment setting that opens its own read-only file of fictional records | `backend/config.py`, `backend/demo.py` |
| Locked profiles | refused at the route (423) and again in storage; the profile list is masked | `backend/access.py`, `db.limit_access`, `backend.main._person_out` |

Ownership is a predicate on the mutation itself, not a prior probe, so there is no window between
checking and writing. `_mutation_scope` also refuses the ambiguous cases outright: a person-scoped
table with `person_id=None` raises, and so does a non-person-scoped table given one.

`db.RecordNotFound` deliberately does **not** distinguish "record does not exist" from "record is not
yours." Distinguishing them would let a caller probe for the existence of another profile's records.
This maps onto a single 404 in the HTTP API — never a 403.

### Proven by

- `tests/test_basic.py::test_update_item_rejects_a_record_owned_by_another_profile`
- `tests/test_basic.py::test_delete_item_rejects_a_record_owned_by_another_profile`
- `tests/test_basic.py::test_person_scoped_write_guard_covers_every_child_table` — all eight person-scoped tables
- `tests/test_basic.py::test_person_and_record_ids_are_keyword_only_on_scoped_writes` — pins the API shape
- `tests/test_basic.py::test_selected_json_backup_excludes_other_profiles`
- `tests/test_records_api.py::test_ai_answers_are_checked_and_see_one_profile`
- `tests/test_api.py::test_demo_serves_the_fictional_family`
- `tests/test_api.py::test_demo_database_file_is_opened_read_only`
- `tests/test_access.py::test_unlocking_opens_one_profile_in_one_browser`
- `tests/test_access.py::test_a_locked_profile_is_masked_and_every_route_refuses_it`
- `tests/test_access.py::test_a_forgotten_check_fails_closed_in_every_helper`
- `tests/test_body_map_services.py::test_retrieval_returns_only_selected_person_records`
- `tests/test_body_map_services.py::test_every_record_adapter_applies_person_filter`
- `web/src/App.test.tsx`: "switching person never shows one person's records under another's name"
- `web/src/pages/health-pages.test.tsx`: "a body area that fails to load never reads as none"

Per `tests/AGENTS.md`: any profile-scoped feature must create **at least two profiles** and assert the
non-selected profile is absent from results, exports, summaries, and AI context.

### Deliberate, documented exceptions

These cross profiles on purpose. Each must stay explicit at the call site — never a silent default.

| Exception | Why | Guard |
|---|---|---|
| `db.list_records(person_id=None)` | returns all rows; `db.export_all_tables` depends on it | callers must pass `person_id=None` explicitly |
| `db.update_record` / `delete_record` with `person_id=None` | `people` has no `person_id` column; needed by `services.update_person`/`delete_person` | scoping a non-person-scoped table raises `ValueError` (`tests/test_basic.py::test_create_record_rejects_person_id_for_unscoped_tables`) |
| `fhir.export_bundle(person_id=None)` | whole-record-set export for interoperability | the route answers only when **no** profile is locked — `backend.access.open_everyone` |
| `imports_exports.import_json_backup` / `import_fhir_bundle` | restore operates on the whole database | routes require every protected profile unlocked (`backend.access.open_everyone`); treat as an administrative operation |

**Migration requirement:** each exception must be re-justified in the new stack. An unscoped repository
method reachable from an HTTP route is a vulnerability regardless of its history here.

---

## 2. Provenance and integrity

**Preserve original values and source information. Never silently alter, merge, normalize,
reinterpret, or overwrite records.** Derived values and AI suggestions must be labeled, reviewable,
and reversible. Imports retain raw data, source, and provenance.

*Why:* a health record whose history can change underneath the user is not a record. Provenance is
also what makes an eventual provider-facing export defensible.

### Enforced today

- Validation rejects rather than coerces: `validation.py` validators return `list[str]` of messages and
  never mutate input.
- CSV import is row-atomic — invalid rows are reported in `{"imported": n, "skipped": [...]}`, never
  partially written (`imports_exports.import_labs_csv`, `import_wearables_csv`).
- Backup restore re-validates every row through `BACKUP_VALIDATORS` before writing.
- Restore updates the row that has the id, or inserts it (`db._restore_row`) — **not** `INSERT OR REPLACE`,
  which would delete and recreate parent rows and orphan children.
- Body-map normalization never mutates the source record; stored mappings take precedence over defaults
  without rewriting them.
- `PRAGMA foreign_keys = ON` on every connection (`db.get_connection`).

### Proven by

- `tests/test_basic.py::test_json_restore_upserts_existing_records_without_deleting_children`
- `tests/test_basic.py::test_json_restore_rejects_malformed_backup_shapes`
- `tests/test_basic.py::test_json_restore_rejects_semantically_invalid_rows`
- `tests/test_storage.py::test_every_value_in_an_old_file_reads_the_same_after_the_upgrade`
- `tests/test_basic.py::test_fhir_import_skips_bad_patient_references_and_missing_required_fields`
- `tests/test_body_map_services.py::test_stored_mapping_takes_precedence_without_mutating_source`
- `tests/test_body_map_summary.py::test_summary_does_not_mutate_input`

---

## 3. Truth labeling

**Clinician-diagnosed conditions, user-reported concerns, system-detected patterns, and AI-generated
explanations must remain distinct.** Never present a concern, wearable anomaly, statistical signal, or
AI inference as a diagnosis.

*Why:* collapsing these categories is how a wellness app becomes an unregulated diagnostic device, and
how a user comes to believe something about their health that no clinician ever said.

### Enforced today

- Abnormality is only asserted when the **source record** carries an abnormal flag or reference range —
  never inferred from a raw value.
- Historical source-flagged records stay visible even when a newer record is unflagged; current status
  may prefer the latest record, but history is not hidden.
- Mapping uncertainty is preserved rather than resolved (e.g. multi-system markers stay multi-system).

### Proven by

- `tests/test_body_map_summary.py::test_raw_values_do_not_create_abnormal_flags`
- `tests/test_body_map_summary.py::test_newer_unflagged_record_preserves_old_flag_as_historical`
- `tests/test_body_map_summary.py::test_uncertain_mappings_return_mapping_uncertain`
- `tests/test_body_map_summary.py::test_mixed_mapping_confidence_keeps_reliable_status_and_surfaces_uncertainty`
- `tests/test_body_map_config.py::test_ast_mapping_preserves_multisystem_uncertainty`
- `web/src/charts/data.test.ts`: "odd dates are left out of charts and counted, and offsets never move the day"
- `web/src/charts/data.test.ts`: "missing and text numbers are never read as zero, and zero is a reading"
- `web/src/charts/data.test.ts`: "only labs carry flags, and no flag stays empty"
- `tests/test_lab_values.py::test_a_boolean_numeric_cell_is_reported_rather_than_stored_as_one`
- `tests/test_lab_values.py::test_workflow_status_vocabularies_cannot_be_mistaken_for_clinical_flags`

---

## 4. Medical safety

**AI and rule output must remain explanatory and non-diagnostic.** Do not diagnose, prescribe,
recommend starting/stopping/changing medication or supplements, estimate prognosis, or suggest that
urgent symptoms can be managed at home. Preserve the medical disclaimer and urgent-care escalation.

Prefer cautious phrasing: "source-flagged," "may be worth discussing," "records show."

### Enforced today

- `ai_safety.Gate` has no shape for a diagnosis, advice, a cause, a prediction or reassurance.
- `ai_notices` puts the emergency line, or a line saying only a clinician can answer, above the reply.
- **New AI text must pass the same check** and have an answer written by the app as its fallback.

### Proven by

- `tests/test_ai_safety.py`
- `tests/test_body_map_summary.py::test_summary_language_is_non_diagnostic`

---

## 5. Privacy and external processing

**Health data never leaves this computer.** The AI model runs here, and there is no online provider to fall back to.

### Enforced today

- `ai_config` refuses any address that is not loopback, ignores proxies, follows no redirects, and skips Ollama's
  cloud models.
- A lint rule bans network modules everywhere else in the app, and `scripts/check_project.py` rejects online
  providers, keys and unknown hosts.
- Every response carries a content policy that lets the page load nothing from elsewhere.
- Only the selected profile's records are given to the model, with a limit for each kind.
- Chat history is not saved.

### Proven by

- `tests/test_ai_config.py`
- `tests/test_access.py::test_every_answer_tells_the_browser_to_load_nothing_from_elsewhere`

---

## 6. Answers come from the records

**Every AI sentence shown is proved against the selected profile's records, and every question gets an answer.** The
app is never dependent on a model to show a person their own records.

### Enforced today

`ai_safety.Gate` shows a sentence only when its whole shape and every fact in it can be checked.
`ai_chat.check_reply` writes the answer from the records when there is no model or nothing can be proved.
`insights.generate_rule_based_insights` uses no model.

### Proven by

- `tests/test_ai_safety.py`
- `tests/test_demo.py`
- `tests/test_body_map_services.py::test_database_error_is_not_reported_as_no_data`: a failure must not be shown as
  "no data," which would read as clinically meaningful

---

## 7. Data handling and experimentation

- Treat `data/phr.db` as private user data. Never inspect, modify, delete, copy, or commit it unless
  explicitly asked and necessary.
- Tests use temporary database paths and fictional data only.
- Use parameterized SQL values and the existing table/column allowlists (`db.TABLE_COLUMNS`).
- **Experimental work must not mutate the real database without a migration and rollback plan.**
- Schema changes must be idempotent for existing databases and ship with regression tests.
- Do not commit secrets, local databases, exported backups, or real health data.

---

## 8. Not yet enforced — required properties of the target system

These are stated as invariants in the project documents but have **no enforcing mechanism today**.
They are requirements on the migration, not descriptions of current behavior. Listing them honestly
is the point: an unenforced invariant that reads as enforced is worse than no invariant.

| Property | Current reality | Owed by |
|---|---|---|
| Real authentication | none — anyone with the running app sees every unprotected profile. Profile passwords are a **local convenience lock**, explicitly not production authorization | slice 4 |
| User-level authorization | profile locks are enforced on the server with expiring sessions (`backend/access.py`), but there are no users or accounts | with sharing |
| Encryption at rest | none | deferred, trigger recorded in `migration_map.md` |
| Audit logs | none — "critical operations are testable and auditable" is currently only half true | deferred |
| Consent tracking | none | deferred |
| Role-based permissions, secure provider sharing | none | post-migration |

---

## 9. Changing this file

Adding, weakening, or removing an invariant is a **Critical** change under
`PHR_LEARNING_PROTOCOL_2026-07-28.md:138`: it requires design and threat assumptions, accept/reject
criteria, failure and isolation tests, a rollback path, full diff review, and documented residual risk.

An invariant is only "enforced" once a test fails when it is violated. When adding one, write the
failing test first and confirm it fails for the intended reason before making it pass.
