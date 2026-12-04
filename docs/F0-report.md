# KORA Edge: Feature 0 (Platform Foundation) Report

_Date: 2026-12-04 · Repository: `N7732/kora_edge` (folder `Official_Backend/SimpleApp/`)_

## 1. Summary

F0 builds the foundation every later feature (F1 to F16) stands on: settings from the
environment, an API base, health checks, structured logging, one error format, tests, and
written decisions.

The work extends the project's **existing structure** (`SimpleApp` project + `Accounts`
app) instead of replacing it. Only one Django app (`Core`) and one plain Python package
(`kora_domain`) were added.

**Status:** 8 of 9 acceptance criteria are met and verified. **56 tests pass on both
PostgreSQL and SQLite** (29 Accounts + 27 Core), Ruff lint is clean, and migrations are up
to date. The CI workflow is ready but has not run on GitHub yet (it runs on the first
push or PR). Remaining: the old `db.sqlite3` in GitHub history (owner decided to only
change the exposed password; see section 6).

## 2. Project structure

```
Official_Backend/
├── Envir/                      Project virtualenv (Python 3.14)
├── docker-compose.yml          PostgreSQL 17 on port 5433 (used when DATABASE_URL is set)
└── SimpleApp/                  ← the Git repository
    ├── manage.py
    ├── requirements.txt        All dependencies (app + Ninja + httpx + psycopg + ruff)
    ├── ruff.toml               Lint rules
    ├── .gitignore              Secrets, caches, SQLite, media ignored
    ├── .env                    Local secrets (git-ignored)
    ├── .env.example            Template of every setting (committed, no secrets)
    ├── .github/workflows/
    │   └── ci.yml              CI: Ruff + checks + tests on PostgreSQL
    │
    ├── SimpleApp/              Django project
    │   ├── settings.py         Env-based, fail-safe settings + JSON logging
    │   └── urls.py             /admin/, /api/v1/ (Core), / (Accounts)
    │
    ├── Core/                   NEW – platform app (F0)
    │   ├── urls.py             The single Django Ninja API (mounted at /api/v1/)
    │   ├── views.py            Health endpoints + async external-API helper
    │   ├── middleware.py       X-Request-ID + problem+json conversion
    │   ├── json_logging.py     JSON log formatter + request_id filter
    │   ├── problems.py         problem+json builder + Ninja error handlers
    │   ├── request_context.py  Holds the current request ID
    │   └── tests.py            27 F0 tests
    │
    ├── Accounts/               EXISTING – identity app (DRF)
    │   ├── models.py           Custom User, Organization, members, audit log ...
    │   ├── views.py            Login, members, password reset, audit logs
    │   ├── templates/          Welcomeemail/welcome.html, Restpassword_process/reset_email.html
    │   └── tests.py            29 tests
    │
    ├── kora_domain/            NEW – framework-free logic (no Django imports)
    │
    └── docs/
        ├── environment.md      Machine specs + setup steps
        ├── F0-report.md        This report
        └── decisions/
            ├── ADR-001-django-and-drf.md
            └── ADR-002-project-structure.md
```

## 3. Work done, step by step

### F0.1 Environment
- Installed and verified: WSL2 (Ubuntu 26.04), Python 3.14, uv, Git, Docker Desktop.
- `docs/environment.md` records the machine: Lenovo 83HD, Intel Core 7 240H
  (10 cores / 16 threads), 7.7 GB RAM, integrated GPU, 512 GB SSD.
- Constraints noted for later features: 8 GB RAM and no dedicated GPU limit local AI models
  (F4). Drive D: has only 8 GB free.

### F0.2 Repository hygiene
- `.gitignore` covers `.env`, `__pycache__/`, `*.sqlite3`, `media/`, tool caches.
  (A wrong line that would have ignored the `SimpleApp/` settings folder was removed.)
- All dependencies are in **one** file: `SimpleApp/requirements.txt`.

### F0.3 Layout
Kept the existing `SimpleApp` + `Accounts` layout. Added `Core` (platform) and
`kora_domain` (pure logic). Reasons in ADR-002.

### F0.4 Custom User model
Already correct in the existing code: `Accounts.User(AbstractUser)` with a unique email,
created in the **first** migration (`0001_initial`), `AUTH_USER_MODEL = 'Accounts.User'`.

### F0.5 Settings from the environment (`SimpleApp/settings.py`)
| Setting | Before | After |
|---|---|---|
| `SECRET_KEY` | Hard-coded insecure fallback in Git | **Required** from `DJANGO_SECRET_KEY`; start-up stops if missing |
| `DEBUG` | Defaulted to `True` | Defaults to **`False`**; `True` only if `DJANGO_DEBUG=True` |
| `.env` file | Always `SimpleApp/.env` | Same, plus `DJANGO_ENV_FILE` override (used by tests) |
| Database | SQLite only | SQLite by default; **PostgreSQL when `DATABASE_URL` is set** (3 s connect timeout) |

A new secret key was generated into the local `.env` (never committed). `.env.example`
documents every variable.

**SQLite vs PostgreSQL difference found:** one Accounts test assumed SQLite's sort order
(`"Logged in"` before `"alpha"`). PostgreSQL sorts in dictionary order. The test now
checks what is true on both databases. This is exactly why the guide asks for
PostgreSQL from day one.

### F0.6 API base: Django Ninja + DRF
- **Django Ninja 1.8** (installed in `Envir`) serves all new endpoints at **`/api/v1/`**.
  The API object lives in `Core/urls.py`. Each future app adds a router with one line.
- **DRF** keeps serving the existing `Accounts` endpoints (`/api/login/`, `/api/me/`, ...).
- Interactive API docs: **`/api/v1/docs`**.

| Endpoint | Type | Purpose |
|---|---|---|
| `GET /api/v1/health/live` | sync | Is the process up? Never touches the database |
| `GET /api/v1/health/ready` | sync | Is the database reachable? 200 or **503** |
| `GET /api/v1/health/external` | **async** | Checks external APIs **concurrently** |

**Async external calls** (`Core/views.py → fetch_many`): calls all URLs at the same time
with `httpx.AsyncClient` + `asyncio.gather`. Each URL has a hard deadline, and one failing
API never blocks the others. Measured on this machine: two real APIs took **5.0 s one after
another** and **1.3 s concurrently**.

### F0.7 Logging
- Every log line is **one JSON object**: `ts`, `level`, `logger`, `message`, `request_id`, ...
- `RequestIDMiddleware` gives every request an ID (or reuses a safe incoming one), returns
  it in the **`X-Request-ID`** header, and writes one access-log line with method, path,
  status and duration.
- The same ID appears in every log line of that request, including inside async views.

### F0.8 Error format
Every error is **`application/problem+json`**:
```json
{"type": "about:blank", "title": "Bad Request", "status": 400,
 "detail": "The request contains invalid fields.", "request_id": "93fa...",
 "errors": {"email": ["This field is required."]}}
```
Covered: DRF validation errors, error responses returned by `Accounts` views, Ninja
validation errors (422), malformed JSON, 401/403/404, and unexpected crashes (500, with no
internal details leaked). This works even with `DEBUG=True`.

### F0.9 Tests and lint
- **56 tests pass**: 29 existing Accounts tests + 27 new Core tests.
- Core tests cover: health (live, ready, 503), request IDs (header, reuse, unsafe input,
  JSON log line), problem+json (6 cases), settings safety (DEBUG default, missing secret
  key, custom user), Ninja and async (docs, concurrency, timeout, degraded result,
  validation, request ID in async logs), and domain purity.
- External APIs are faked in tests (`httpx.MockTransport`), so tests never need the internet.
- **Ruff**: clean (5 small whitespace/unused-import fixes in Accounts).

### F0.10 Decisions (ADRs)
- **ADR-001**: Django, with Ninja for new and async APIs and DRF for the existing Accounts
  API. Includes the async-transaction trade-off: _fetch asynchronously, save synchronously_.
- **ADR-002**: Django apps for delivery, plus `kora_domain` with no Django, enforced by a test.

### Accounts email templates
The welcome and password-reset emails now use the project's own templates
(`Welcomeemail/welcome.html`, `Restpassword_process/reset_email.html`), with the design
kept. Placeholders were replaced with real data: name, organisation, login email,
temporary password, the real reset link (button + fallback) and the expiry time. Dead `#`
links and the JavaScript button (blocked by email apps) were replaced.

## 4. Acceptance criteria

| # | Criterion | Status |
|---|---|---|
| 1 | Clone → configure `.env` → migrate → runserver works | ✅ Verified on a fresh copy with a brand-new virtualenv |
| 2 | `/live` 200, `/ready` 503 when the DB is down | ✅ Verified live: PostgreSQL stopped → 503, started → 200 |
| 3 | `X-Request-ID` on every response, same ID in JSON logs | ✅ |
| 4 | Bad request returns problem+json, not HTML | ✅ |
| 5 | Custom User set before the first migration | ✅ |
| 6 | No secret in Git, `DEBUG` False by default | ✅ in code and in new commits. ⚠️ Old commit `4e40324` on GitHub still has `db.sqlite3` (1 user hash) and the old, now unused key |
| 7 | CI green, ≥ 5 tests | ✅ Workflow ready (lint + checks + 56 tests on PostgreSQL). ⏳ Turns green on the first push/PR |
| 8 | Domain package has no `import django` | ✅ enforced by a test |
| 9 | ADR-001 and ADR-002 written | ✅ |

## 5. Verified live (development server)

| Request | Result |
|---|---|
| `GET /api/v1/health/live` | `200 {"status": "ok", "checks": {}}` + `X-Request-ID` |
| `GET /api/v1/health/ready` | `200 {"status": "ok", "checks": {"database": "ok"}}` |
| `GET /api/v1/health/external` | Google ok, GitHub ok, fake host `failed (ConnectError)` → `degraded` |
| `GET /api/v1/health/external?timeout=99` | `422` problem+json with field error |
| `GET /nope` (DEBUG on) | `404` problem+json (no HTML page) |
| `POST /api/login/` with `{}` | `400` problem+json with field errors |
| `GET /api/me/` (DRF) | `401`: DRF still works |
| `GET /api/v1/health/ready` with PostgreSQL **stopped** | `503` problem+json `{"checks": {"database": "unavailable"}}` in ~3 s; `/live` still `200` |
| Same, after PostgreSQL **restarted** | `200` again, no server restart needed |

**Fresh-machine check:** a copy of the repository files (no `db.sqlite3`, `.env` or `.pyc`)
with a new virtualenv: `pip install -r requirements.txt` → `cp .env.example .env` →
`migrate` → `runserver` → `/ready` 200. All 56 tests and Ruff pass there too.

## 6. Open items

### Done in the follow-up step
1. ✅ **CI workflow restored**: `SimpleApp/.github/workflows/ci.yml`, now with a
   **PostgreSQL 17 service**: install → Ruff → `check` → migrations check → tests.
2. ✅ **`.env.example` restored**, including `DATABASE_URL`, `EXTERNAL_CHECK_URLS`,
   `LOG_LEVEL` and email settings.
3. ✅ **Git clean-up**: `db.sqlite3` and 18 `.pyc` files are no longer tracked (they stay on
   disk). Local commit `594817d`. Correction: the migration `.py` files were already
   committed; an earlier check wrongly reported them missing.
5. ✅ **PostgreSQL**: optional via `DATABASE_URL` (SQLite stays the default),
   `psycopg[binary]` added to `requirements.txt`, tests pass on both databases.

### Still open
4. **Old data on GitHub**: commit `4e40324` on `master` still contains `db.sqlite3` (1 user
   email + password hash) and the old key. **Decision: history is not rewritten.** The owner
   changes that account's password (`python manage.py changepassword <username>`) and
   anywhere the same password is reused. The old key is no longer used anywhere.
6. **Commit and push the F0 work.** Everything except the clean-up commit is still
   uncommitted. CI runs on the first push or PR.
7. **Editor**: select `Official_Backend/Envir` as the VS Code interpreter
   (`.vscode/settings.json` added). Optionally delete the unused `.venv` and `.venv-1`.

## 7. Answers to the review questions

1. **Why does `/ready` check the database while `/live` does not?**
   `/live` decides whether the process should be **restarted**. If it checked the database, a
   database outage would make the orchestrator restart healthy app processes over and over.
   `/ready` decides whether the instance should **receive traffic**, so it must fail while
   the database is unreachable.
2. **What would break if the custom User model were added in F1 instead?**
   All earlier migrations (admin, auth tokens, sessions) would reference `auth.User`.
   Switching later means rewriting migration history and moving data and foreign keys by
   hand. Django's documentation calls this very painful.
3. **Why does `DEBUG` default to False?**
   A forgotten setting must fail safe. With `DEBUG=True` in production, error pages expose
   settings, SQL queries and stack traces to anyone.

## 8. Decisions taken with the project owner

| Question | Decision |
|---|---|
| API framework | Ninja for new endpoints; keep DRF for the existing Accounts API |
| Where platform code lives | New `Core` app inside `SimpleApp/` |
| Database | SQLite by default; PostgreSQL when `DATABASE_URL` is set (used in CI) |
| Domain package | `SimpleApp/kora_domain/` |
| Accounts URLs | Stay at `/api/...` (not moved under `/api/v1/`) |
| Docs location | `SimpleApp/docs/` (inside the repository) |
| Email templates | Use the owner's own templates only |
| Git index clean-up | Done (local commit `594817d`) |
| Old `db.sqlite3` in GitHub history | Not rewritten; owner changes the exposed password |

## 9. Next step

Close the open items in section 6, open the F0 pull request, and after approval and merge
start **F1: Identity and organisations (tenancy)**. That work builds on the existing
`Organization` and `OrganizationMember` models in `Accounts`.
