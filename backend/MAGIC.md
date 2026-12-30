# The Magic List

Behaviors that are not obvious from reading one file.

- Every request starts with access to nobody (`db.limit_access`). A route that forgets `OpenPerson`
  fails instead of leaking.
- `open_person` is `async` so the limit is set in the request's own context, where the route sees it.
- Code outside the API has access to everyone by default.
- Dates come back as the text the source wrote, not as date objects. `db.py` reads them as text.
- A value a column cannot hold lives in `unreadable_values`, so a required column can be NULL.
- Filtering and sorting treat those set-aside values by their own text, so old results do not vanish.
- Writes on SQLite start with `BEGIN IMMEDIATE`, so they wait for the lock instead of failing late.
- `DB_PATH` is read when called, not used as a default argument, so tests can replace it.
- The demo database is opened with `mode=ro`, so SQLite itself refuses writes.
- Importing `backend.main` opens nothing. `backend.asgi` is the entry point that does.
- Only `backend.asgi` turns on AI replay for the demo.
- `now_iso` exists only in `db.py`, and gives local time with no zone.
