# Backend

The FastAPI server behind the web client, on your own computer and in the hosted demo.
`docs/current_system.md` explains how it fits together.

| File | Holds |
|---|---|
| `main.py` | App factory, request guard, profile routes |
| `access.py` | Sessions, locks, `OpenPerson`, `open_everyone` |
| `records.py` | `RECORD_TYPES` and the record routes |
| `reports.py` | Dashboard, summaries, conditions, body map, insights, chat, AI settings |
| `transfer.py` | Imports and exports |
| `schemas.py` | Profile request and response models |
| `models.py` | The database schema |
| `typed_values.py` | Keeping values a typed column cannot hold |
| `upgrade.py`, `migrations/` | Upgrading an existing file |
| `config.py`, `demo.py` | Settings and the demo database |
| `asgi.py`, `local.py` | Entry points: development and the demo, and `start.command` |

Run it from the repository root:

```bash
.venv/bin/uvicorn backend.asgi:app --reload
```

The API's description is at <http://127.0.0.1:8000/api/openapi.json>. This opens `data/phr.db`; set `PHR_DB_PATH` for
another file, or `PHR_DEMO=1` for the fictional family.

Test it:

```bash
./scripts/verify.sh tests/test_api.py tests/test_records_api.py tests/test_access.py tests/test_storage.py
```
