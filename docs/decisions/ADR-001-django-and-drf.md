# ADR-001: Django, with Django Ninja for new APIs and DRF for the existing Accounts API

- **Status:** Accepted
- **Date:** 2026-12-04
- **Feature:** F0, Platform foundation

## Context

KORA needs, from day one: a relational data model with migrations (tasks, models,
organisations, audit records), authentication and per-tenant permissions, an admin
interface for inspecting state during experiments, and a JSON API that a dashboard (F12)
and external clients can call.

The candidates were:

1. **FastAPI** with SQLAlchemy and Alembic
2. **Django + Django Ninja** (type-hinted, Pydantic-based, async-friendly API layer)
3. **Django + Django REST Framework (DRF)**

## Decision

Use **Django 5.2** with **two API layers side by side**:

| Layer | Used for | Where |
|---|---|---|
| **Django Ninja** | All **new** endpoints (F0 onwards), especially **async** ones that call external APIs | One `NinjaAPI` in `Core/urls.py`, mounted at `/api/v1/`. Each app adds a `Router` from its own `views.py` |
| **Django REST Framework** | The existing `Accounts` API (`/api/login/`, `/api/me/`, ...) | `Accounts/views.py`, unchanged |

Why not one of them only:
- The `Accounts` app is already built and tested on DRF: login and logout, token auth,
  organisations, member registration, password reset, audit logs and throttling. Rewriting
  it would cost days and add no capability.
- KORA will **fetch data from external APIs** (cloud models, F8; network facts, F5). Ninja
  supports `async def` views natively, so one request can call many external APIs
  **concurrently** (`asyncio.gather` + `httpx.AsyncClient`, see `Core/views.py::fetch_many`).
  DRF views are synchronous only.
- Ninja validates input with type hints (Pydantic) and generates interactive docs at
  `/api/v1/docs` automatically.

Both layers share the same platform behaviour, because it lives in middleware and `Core`:
`X-Request-ID`, JSON logs, and problem+json errors (`Core/problems.py` installs Ninja
handlers; `ProblemDetailsMiddleware` covers DRF).

## Consequences

**Positive**
- Django gives us the ORM, migrations, the custom User model, admin, sessions and security
  middleware out of the box. FastAPI would need us to assemble and maintain each of these.
- DRF is mature and well documented. It has built-in authentication classes, permissions,
  throttling (already used for login and password reset) and `django-filter` integration.
- One framework means one set of conventions for every later feature (F1 to F12).

**Negative / trade-offs**
- Two API styles in one project: developers must know that **new endpoints use Ninja**
  and that DRF is only for the existing `Accounts` API. Moving `Accounts` to Ninja later
  is possible, one endpoint at a time.
- **Async and transactions.** Ninja async views can `await` external APIs, but
  **the Django ORM's transaction API (`transaction.atomic`) does not work in async code**.
  The rule is: **fetch asynchronously, then save synchronously**. Wrap the database work
  in `sync_to_async` (a normal function with `transaction.atomic` inside). FastAPI with an
  async database driver could `await` inside a transaction. We accept this trade-off because:
  - KORA's long-running work (model inference, F4/F8; regular data syncs) runs in
    **workers** (F7), not inside HTTP requests. Async views are for short calls a user
    waits for.
  - Correct transactions matter more to us than raw request concurrency: task state
    transitions (F2) must be atomic.
- httpx's `timeout` limits each step of a call (connect, read), not the whole call. External
  calls therefore also get a hard total deadline (`asyncio.timeout`, see `fetch_many`).
- Errors: DRF's default `{"detail": ...}` body is not RFC 9457. We fixed this centrally
  with `Core.middleware.ProblemDetailsMiddleware`, so every error is `application/problem+json`.

## Alternatives rejected

- **FastAPI:** excellent for async and typing, but we would rebuild admin, auth, migrations
  and the user model by hand, and lose the working `Accounts` code.
- **DRF only:** no native async views, so external API calls would run one after another.
  Measured on the development machine: two real APIs took 5.0 s one at a time and 1.3 s
  concurrently with Ninja + `asyncio.gather`.
- **Ninja only (rewrite Accounts now):** days of work on tested code for no new capability.
