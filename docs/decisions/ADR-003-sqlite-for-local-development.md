# ADR-003: SQLite for local development, PostgreSQL in CI

- **Status:** Accepted
- **Date:** 2026-12-04
- **Feature:** F0, Platform foundation

## Context

The F0 guide asks for PostgreSQL from day one, because SQLite and PostgreSQL behave
differently in some cases (locking, sorting, text matching), and those differences should
not surprise us late in the project.

The development machine has limits (see `docs/environment.md`): 8 GB RAM, and only 8 GB
free on the project drive. Running PostgreSQL in Docker all day costs memory and disk,
and adds a step (start Docker) before every work session.

## Decision

- **Local development uses SQLite by default** (`db.sqlite3`). Nothing to install or start.
- **PostgreSQL is used whenever `DATABASE_URL` is set** (`SimpleApp/settings.py`).
  `docker compose up -d db` in `Official_Backend/` starts one on port 5433.
- **CI always runs on PostgreSQL 17** (`.github/workflows/ci.yml`). Every pull request is
  tested on the real database type, so no difference can reach `master` unnoticed.

## Consequences

**Positive**
- Simple daily work: `runserver` works without Docker.
- Lower memory and disk use on the development machine.
- PostgreSQL differences are still caught, at the latest in CI.

**Negative / risks**
- A bug that only appears on PostgreSQL is found in CI, not while coding. **This already
  happened once:** an Accounts test expected SQLite's sort order (`"Logged in"` before
  `"alpha"`). PostgreSQL sorts in dictionary order, so the test failed. Fixed in F0.
- Known differences to watch:
  - **Locking:** SQLite ignores `select_for_update()`. Tests can pass on SQLite while two
    workers grab the same task on PostgreSQL. This matters in **F7** (worker and queue).
  - **Text search:** `__contains` ignores upper/lower case on SQLite (for plain letters) but not on PostgreSQL.
  - **Sorting** of text with mixed upper/lower case (seen above).

## Rules that keep this decision safe

1. Before merging any feature that touches the database, run the tests once locally on
   PostgreSQL:
   ```
   docker compose up -d db                      # in Official_Backend/
   set DATABASE_URL=postgres://kora:kora@localhost:5433/kora
   ..\Envir\Scripts\python.exe manage.py test   # in SimpleApp/
   ```
2. A red CI on PostgreSQL blocks the merge, even when tests pass locally on SQLite.

## When to revisit

Switch local development to PostgreSQL **at the start of F7** (worker and offline queue).
There, row locking (`select_for_update`) is part of correct behaviour, and SQLite would hide
bugs instead of showing them.
