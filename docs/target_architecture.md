# Target Architecture

**Finished.** The planned move off Streamlit is done. `docs/current_system.md` describes the result,
including the rules that came from this plan. The framework decisions are in `docs/adr`.

## Built as planned

- FastAPI backend, React and TypeScript client built with Vite, SQLAlchemy and Alembic.
- Typed columns, `CHECK` constraints, cascading deletes, portable types, tests on two engines.
- Access checked at the route and again in storage. Locked data is masked on the server.
- `validation.py` kept as the shared rule layer and wrapped at the API.
- A client typed from the OpenAPI schema.

## Changed from the plan

| Plan | Built | Why, as the code shows it |
|---|---|---|
| Repository classes and ORM objects | Functions in `db.py`, plain dicts | One access check in `db.py` covers every caller |
| A Pydantic model per record | Dict bodies checked against `RECORD_TYPES` | One description drives routes and pages |
| Field config moved to TypeScript | Served by `GET /api/record-types` | No second copy for record pages |
| Report rows the new columns reject | Kept verbatim in `unreadable_values` | No record is lost or altered by an upgrade |
| Real authentication | Expiring sessions for profile locks | The lock is for a shared family computer |

## Still open

- One `LLMProvider` interface. Chat and insights still have separate retry code.
- Time zones on `created_at` and `updated_at`.
- The items under deferred decisions in `docs/migration_map.md`.
