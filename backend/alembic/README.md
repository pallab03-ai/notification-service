# Alembic migrations

Database schema migrations for the Push Notification System.

## Quick start

```bash
# Apply the latest migration
alembic upgrade head

# Roll back the last migration
alembic downgrade -1

# Roll back everything
alembic downgrade base

# Generate a new migration (autogenerate from model changes)
alembic revision --autogenerate -m "add foo column"

# Emit the SQL for a migration without applying it
alembic upgrade head --sql
```

## Layout

| File | Purpose |
|------|---------|
| `env.py` | Alembic environment - sync engine, online / offline modes, naming convention |
| `script.py.mako` | Template for new migration files |
| `versions/` | One file per migration, named `<revision-id>_<slug>.py` |

## Connection

The DSN is read from the `DATABASE_SYNC_URL` environment variable
(matches the contract from `app.database.config.DatabaseSettings`).
Alembic runs **synchronously** via `psycopg2`, even though the
runtime application uses `asyncpg`. The two DSNs are wired up in
`.env.example` (`DATABASE_SYNC_URL` vs `DATABASE_ASYNC_URL`).

## Naming convention

`env.py` sets a deterministic naming convention on
`Base.metadata`. New constraints get names like:

| Kind | Template | Example |
|------|----------|---------|
| PK   | `pk_<table>` | `pk_users` |
| FK   | `fk_<table>_<col>_<ref>` | `fk_devices_user_id_users` |
| UQ   | `uq_<table>_<col>` | `uq_users_email` |
| CK   | `ck_<table>_<rule>` | `ck_devices_platform` |
| IX   | `ix_<col_label>` | `ix_devices_user_id` |

This keeps `alembic revision --autogenerate` diffs stable.

## Conventions

- One migration per change set. The slug describes the change
  in lowercase, e.g. `add_devices_metadata`.
- Reversible: every `upgrade()` has a matching `downgrade()`.
- Pure DDL: no `INSERT`, no application code.
- Forward-only migrations: avoid destructive renames or
  data backfills; ship those in their own migration.

## When to write a new migration

1. Model change in `app/models/`
2. Run `alembic revision --autogenerate -m "<slug>"`
3. **Review the generated file** - autogenerate misses:
   - enum value changes
   - server-side `CHECK` constraints
   - `JSONB` defaults
   - table-level `__table_args__` indexes in some edge cases
4. Run `alembic upgrade head` against a fresh test database
5. Commit the migration file alongside the model change
