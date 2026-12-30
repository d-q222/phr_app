"""Alembic runs inside the app, on a connection ``backend/upgrade.py`` opens."""

from alembic import context

from backend.models import Base

connection = context.config.attributes.get("connection")
if connection is None:
    raise SystemExit("Migrations run through backend.upgrade, which backs the file up first.")

context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
with context.begin_transaction():
    context.run_migrations()
