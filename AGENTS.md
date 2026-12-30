# Codex Repository Instructions — Local-First Family PHR

## 1. Product boundary

This repository is a local-first personal health record prototype: a React client, a FastAPI server, an
Electron window, and SQLite.
It organizes family health information; it is not a production health platform, medical device,
diagnostic system, emergency service, or HIPAA-ready deployment.

Preserve these boundaries in code, UI text, documentation, tests, and AI prompts.

## 2. Read only the context needed

Before changing code, read:

1. `README.md` for product behavior and operating instructions.
2. `docs/current_system.md` for the current architecture, layering, and failure modes.
   `docs/CODEBASE_SWEEP.md` is superseded for architecture -- read it only for the `Open P1`
   tracker and the historical audit record.
3. The directly affected source files and tests.
4. `docs/body_map_prd.md` only for body-map work; its Streamlit instructions are out of date.
5. `docs/body_map_implementation_notes.md` only when continuing body-map implementation.

Do not load the entire body-map PRD for unrelated tasks. Do not repeatedly rescan the whole
repository after the relevant execution path has been identified.

## 3. Architecture and ownership

Keep responsibilities separated:

- `web/`: the React client. `src/pages` holds one file per page; `RecordPage.tsx` draws every kind of
  record from what the API describes. `src/charts` holds chart calculations apart from their drawing.
- `desktop/`: the Electron window, its launch token, and the script that builds a Mac app.
- `backend/main.py`: the app factory, request guards, and people, passwords and locks.
- `backend/access.py`: who may open which profile. Every person-scoped route takes `OpenPerson`.
- `backend/records.py`: `RECORD_TYPES`, the one description of each kind of record and its form.
- `backend/reports.py`, `backend/transfer.py`: reports and AI; files in and out.
- `backend/models.py`, `backend/upgrade.py`, `backend/migrations/`: the schema and safe upgrades.
- `backend/desktop.py`: the server for one desktop window. `backend/demo.py`: the public demo's data.
- `db.py`: connections, allowlisted CRUD, transactions, and the storage-level profile lock.
- `services.py`: profile-scoped business queries, summaries, filtering, and application services.
- `validation.py`: input normalization and validation before persistence.
- `models.py`: shared controlled option lists and simple domain constants.
- `security.py`: profile-password hashing.
- `imports_exports.py`: CSV and JSON backup import/export orchestration.
- `fhir.py`: local-record/FHIR conversion and validation boundaries.
- `insights.py`: rule-based and AI-assisted health insight generation with safety constraints.
- `ai_chat.py`: selected-profile AI chat context, provider calls, and errors.
- `ai_safety.py`: deterministic check of AI text against the records, before anyone sees it.
- `ai_config.py`: AI provider configuration, model candidates, token/context limits, and secrets.
- `body_map_config.py`, `body_map_services.py`, `body_map_summary.py`: body parts and mappings, their
  records, and conservative current/historical status.
- `condition_config.py`, `condition_services.py`: which records are commonly kept for a condition.

Routes stay thin: check access, call a service, return a schema. Business rules live in the Python
services, never in a route or a React component.

## 4. Non-negotiable data invariants

### Profile isolation

- Every health-data read, write, summary, export, AI context, and body-map query must be scoped to
  the selected `person_id` unless the feature explicitly and safely supports an all-profile view.
- Never use an implicit first profile or fallback profile when a patient reference is unresolved.
- Preserve database-path scoping so demo/session databases cannot share state with the real DB.
- API routes take `OpenPerson`, never a bare `person_id`. `db.limit_access` refuses anything else.
- Locked profiles must not leak health data through tables, exports, summaries, settings, AI context,
  cached/session state, error messages, or helper functions.

### Persistence

- Use parameterized SQL values and existing table/column allowlists.
- Preserve `PRAGMA foreign_keys = ON`.
- Do not use SQLite `INSERT OR REPLACE` for parent rows; it can delete and recreate records.
- Treat `data/phr.db` as private user data. Never inspect, modify, delete, copy, or commit it unless the
  user explicitly asks and the action is necessary.
- Tests must use temporary database paths and fictional data.
- Schema changes must be idempotent for existing databases and accompanied by regression tests.
- Do not add a dependency or persistent table when deterministic service-layer logic is sufficient.

### Secrets and external services

- Never read or print `.streamlit/secrets.toml` (an older setup may have left one), API keys, tokens, Keychain values, or secret-bearing
  environment variables.
- Do not commit secrets, local databases, exported backups, or real health data.
- Do not make real AI-provider calls in tests. Mock `urllib`/provider boundaries.
- Preserve explicit user acknowledgement before selected health context is sent to an AI provider.
- Send only the minimum selected-profile context required for the requested operation.

## 5. Medical-safety invariants

- Do not diagnose, prescribe, recommend starting/stopping/changing medication or supplements,
  estimate prognosis, or suggest that urgent symptoms can be managed at home.
- Do not infer that a raw lab value is abnormal unless the source record provides an abnormal flag or
  an existing, explicitly approved deterministic rule supplies that interpretation.
- Prefer cautious language such as “source-flagged,” “may be worth discussing,” and “records show.”
- Preserve historical source-flagged records; do not hide them because a newer record is unflagged.
- Current status may prefer the latest record, but historical context must remain visible.
- Retain the existing medical disclaimer and urgent-care escalation behavior.
- Any new AI output path must pass provider text through `ai_safety.review_reply` before display and
  must have a rule-based or safe failure mode, as `insights.py` and `ai_chat.py` do.

### Open P1 safety work

Temporary tracker: delete each item after its fix and regression tests pass; delete this subsection
when no items remain.

Do not lose these known gaps when planning related changes:

- `ai_safety.py` checks free prose, and free prose can always be reworded: an independent review kept
  finding unsafe sentences built only from harmless words. Known attacks are regression tests, but the
  gap closes only when the provider returns structured choices (record ids, question kinds) that this
  app turns into sentences itself. Do not describe the check as a guarantee.
## 6. Work process

For any non-trivial task:

1. Restate the concrete acceptance criteria internally.
2. Inspect the smallest relevant execution path.
3. Check existing tests and local conventions before designing new abstractions.
4. Produce a short implementation plan when multiple files or a schema are affected.
5. Implement the smallest coherent change.
6. Run focused tests first.
7. Run the full verification script once the change is stable.
8. Review the final diff for profile leakage, data loss, medical overclaiming, and unnecessary scope.
9. Update documentation only where behavior, setup, schema, or a PRD implementation log changed.

Do not ask the user for information that can be determined from the repository. Do not perform broad
cleanup, unrelated refactors, dependency upgrades, or formatting churn while implementing a feature.

### 6.1 Before writing new code (necessity ladder)

Read the relevant execution path first — be lazy about the solution, never about reading. Then walk
this ladder in order and stop at the first step that satisfies the requirement:

1. Does this need to exist at all? If the requirement is speculative or "for later," skip it (YAGNI).
2. Does the codebase already do this? Reuse the existing `services.py`/`db.py`/helper.
3. Does the platform underneath already do it? Use its primitive instead of rebuilding it a layer up.
4. Does the standard library or an already-installed dependency cover it? Use it; add nothing.
5. Is it a one-line or single-function change? Write that; do not scaffold around it.
6. Only then write the minimum new code, in the module that already owns that responsibility (§3).

"Platform" in step 3 means any layer this code already runs on and did not choose per feature: the
language runtime, the UI framework, the datastore engine, the OS, the CI system. Prefer a schema
constraint, an index, a generated column, a built-in widget, a framework lifecycle hook, or a runtime
feature over application code that reproduces it — the layer beneath you cannot be bypassed by a
future caller that forgets to call your helper. For the current stack that means the browser (dialogs, date inputs,
form controls), React, FastAPI and SQLite (constraints, indexes, `PRAGMA`s); when the stack changes
the examples change and the step does not. A platform primitive backs up boundary validation (§4), it
never replaces it.

Do not add a new class, module, config layer, dependency, table, or "future override" hook until a
second concrete caller exists. Safety, validation, and profile isolation (§4, §5) are never what gets
minimized — this ladder trims scope, not correctness.

### 6.2 When structure has earned its place (add it now)

The ladder biases toward less; these signals are the counterweight. When one fires, the abstraction is
justified by a second real instance, not a hypothetical — build it rather than copy-paste again:

- Third copy of the same logic (rule of three) → extract the shared helper now, not before.
- A previously-skipped hook gains an actual second caller → build it.
- One logical change forces edits in 3+ spots → a seam is missing; the concept wants one home.
- A function stops fitting on a screen or mixes concerns → split by responsibility per §3.
- A test is hard to write because logic is tangled in rendering → separate pure logic (§9).
- The same 4+ args are threaded everywhere → a small data object (not a framework) is now cheaper.

Add structure in response to a second concrete instance, never in anticipation of a hypothetical one.

## 7. Delegation and model-routing policy

The main agent owns requirement interpretation, architecture, cross-module changes, integration,
security decisions, schema strategy, and final verification.

Delegate only work that is bounded, independently verifiable, and cheaper than carrying its raw output
in the main context.

Use project agents as follows:

- `explorer`: read-only symbol/file lookup, execution-path tracing, and concise repository maps.
- `test_runner`: run existing checks and summarize failures by root cause; never edit source.
- `mechanical_editor`: exact repetitive transformations with explicit files and acceptance criteria.
- `implementer`: a bounded module or function whose interface and tests are already defined.
- `reviewer`: independent correctness/regression review of a meaningful completed diff.
- `privacy_safety_reviewer`: only for changes touching profile isolation, exports, security, AI health
  context, medical summaries, FHIR patient attachment, or destructive database behavior.

Delegation limits:

- Prefer zero subagents for small tasks.
- Prefer one explorer or one test runner for ordinary tasks.
- Use at most three subagents unless work is genuinely independent.
- Do not parallelize tightly coupled writes.
- Do not let subagents spawn subagents.
- Do not delegate the same question to multiple agents merely to create a “council.”
- Require concise findings, file paths/symbols, and unresolved uncertainties; do not return raw logs.
- The main agent must inspect material diffs and verify all consequential worker conclusions.

## 8. Token and tool efficiency

- Use deterministic tools before model reasoning: `rg`, `find`, Python/pytest, SQLite test fixtures,
  formatters, and static checks.
- Search for symbols and call sites before opening entire large files.
- Read targeted line ranges after search results identify relevant code.
- Reuse facts already established in the current task.
- Run the narrowest relevant test during iteration; do not run the full suite after every edit.
- Summarize test failures; do not paste complete logs unless the exact log is needed to diagnose.
- Do not generate boilerplate that an existing helper or local pattern already covers.
- Do not add an orchestration framework to this application merely to coordinate coding work.

## 9. Coding standards

- Target Python 3.12+.
- Preserve `from __future__ import annotations` in modules that already use it.
- Follow existing plain-function/module style; do not introduce classes or frameworks without a clear
  need.
- Add type hints to new public/service functions where practical.
- Add short docstrings to important service functions, especially body-map functions. State inputs,
  outputs, touched record types/tables, and assumptions.
- Keep pure transformation and summary logic separate from rendering.
- TypeScript stays strict. API types come from `npm run --prefix web api:types`; never write them by hand.
- Keep provider/network calls behind narrow functions that can be mocked.
- Validate at import/UI boundaries before persistence.
- Preserve stable ordering and explicit tie-breakers for “latest” calculations.
- Prefer clear code over compressed clever code.

## 10. Testing policy

Primary full check:

```bash
./scripts/verify.sh
```

It runs lint, the suite on SQLite and on PostgreSQL (needs Docker), and the web client side by side, and
prints one line per check. Failures print the end of their log.

Tests only (`verify.sh` also runs the ruff and compile gates, so this does not replace it):

```bash
.venv/bin/python -m pytest -q
```

During iteration, run focused tests, for example:

```bash
.venv/bin/python -m pytest -q tests/test_basic.py -k "profile or export"
```

Requirements:

- Add a regression test for every bug fix.
- Add service/pure-function tests for new behavior before relying on UI-only testing.
- Test selected-profile isolation and a second profile for any profile-scoped feature.
- Test locked-profile behavior for exports, settings, or AI-context changes.
- Test malformed, missing, duplicate, and unknown data where relevant.
- Mock all AI/network calls and avoid real sleeping in retry tests.
- For schema changes, test new database initialization and compatibility with an existing database.
- Do not weaken existing assertions to make a change pass.

If the full test suite cannot run because an expected file or dependency is absent, run all available
checks and report the exact limitation.

## 11. Body-map-specific rules

For body-map tasks, follow `docs/body_map_prd.md` and implement one numbered part at a time unless the
user explicitly requests otherwise.

Mandatory rules:

- Organ-first UI; body systems are internal mapping concepts.
- Use canonical IDs from the PRD.
- Store mappings in code/service logic, not in the SVG.
- Retrieval must be profile-scoped and normalize records across available record types.
- Use source flags; do not independently diagnose from raw values.
- Use only conservative status labels defined by the PRD unless a documented requirement changes.
- Keep old flagged records visible and separate current from historical context.
- Treat the SVG as replaceable.
- Update `docs/body_map_implementation_notes.md` after each completed part.
- Do not create `part1.py`, `part2.py`, or other process-named source files.

## 12. Documentation and completion report

Update `README.md` when setup, environment variables, supported behavior, safety boundaries, or user
operations change. Update `docs/current_system.md` for meaningful architecture changes, not for every small edit.
`docs/CODEBASE_SWEEP.md` is historical -- amend it only to close an `Open P1` item.

At completion, report:

1. What changed.
2. Files changed.
3. Tests/checks run and their results.
4. Assumptions or limitations.
5. Any migration or manual verification required.

Do not claim tests passed unless they were actually run successfully.
