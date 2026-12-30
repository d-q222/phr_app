# API v1

The routes, parameters and shapes are generated from the code. Do not write them out here.

- Running server: `/api/docs` (page) and `/api/openapi.json`.
- Committed copy: `web/openapi.json`, written by `scripts/export_openapi.py`.
- Client types: `web/src/api/schema.ts`. Regenerate both with `npm run --prefix web api:types`.

The desktop server also requires its launch token on every request, the docs included.

This file holds only what the generated spec cannot say.

## Status codes

| Code | Meaning |
|---|---|
| 400 | Host other than `127.0.0.1` or `localhost` (not in the demo) |
| 403 | Wrong password, missing launch token, write from another site, or write in the demo |
| 404 | No such profile or record, or the record belongs to someone else |
| 413 | Uploaded file over 100 MB |
| 422 | Bad input, unknown field or table, missing AI consent, or an import that changed nothing |
| 423 | Profile is locked, or an all-profile action while any profile is locked |
| 429 | Too many password tries: 5 per profile in 30 seconds |
| 502 | The AI provider failed (chat only; insights falls back) |
| 503 | Database busy; retry |

There is no 401: there are no accounts.

`detail` is a string, or a list. A refused form lists `{"field": ..., "message": ...}`, with a null
field for the whole form. FastAPI's own input errors use `msg` and `loc`.

## Locking

- `POST /api/people/{person_id}/unlock` sets the session cookie. A session ends after 15 quiet
  minutes or 8 hours.
- `POST .../lock` locks the profile in this browser only.
- Setting a password locks the profile in every browser, including the caller's.
- `GET /api/people` always lists a locked profile, with only `id`, `locked`, `has_password`, the hint
  and the name "Protected profile".
- `/api/export/...` and the FHIR and backup imports need every protected profile unlocked.

## Records

- `{table}` is one of those in `GET /api/record-types`, which also gives fields and sort order.
- `POST` and `PATCH` accept only listed fields.
- `PATCH` changes the fields sent and no others. An empty string clears a field.
- `PATCH` refuses only problems it causes, or that concern a field it sends. An odd value already
  stored does not block other edits.
- `POST` derives a lab's `numeric_value` when `result_value` is a plain number. `PATCH` does so only
  when it changes `result_value` and sends no `numeric_value`.

`PATCH /api/people/{person_id}` works the same way. It cannot change the password.

## Imports

The request body is the file itself. Each import is all or nothing. `clear_existing=true` applies to
FHIR and backup imports. `counts` is null after a backup restore.

## Demo

Every non-read request answers 403 except paths ending `/insights` or `/chat`. Chat answers only the
`example_questions` from `GET /api/ai`.
