# ADR-002: Django apps for delivery, a separate framework-free domain package

- **Status:** Accepted
- **Date:** 2026-12-04
- **Feature:** F0, Platform foundation

## Context

KORA's research contribution is its decision logic: the task state machine (F2) and the
adaptive router (F6). That logic must be:

- **testable in isolation and fast**, so routing experiments (F11) can run thousands of
  cases without a web server or a database;
- **reusable** from more than one entry point: HTTP API views, background workers (F7),
  and experiment scripts;
- **stable** when the delivery layer changes (for example, adding async views or swapping DRF
  for something else later).

If this logic lives inside Django views or models, it inherits Django's import-time setup,
database access and request objects, and becomes hard to test or reuse.

## Decision

The project inside `SimpleApp/` is split into three kinds of package:

```
SimpleApp/
  SimpleApp/      Django project: settings.py, urls.py, wsgi/asgi
  Core/           Platform app (F0): the Ninja API (urls.py), health probes,
                  request-ID + JSON logging
                  middleware, problem+json errors. No business data.
  Accounts/       Identity app: custom User (AUTH_USER_MODEL = 'Accounts.User'),
                  organisations, members, auth, password reset, audit log.
  kora_domain/    Plain Python. State machine, router, policies. NO Django.
  docs/           environment.md, decisions/ (ADRs)
```

Rules:

1. **Django apps are the delivery layer.** They own HTTP, the ORM, admin and auth. Each app
   has one clear responsibility: `Core` = platform, `Accounts` = identity/tenancy. Later
   features add their own apps (for example `Tasks`, `Registry`) next to them.
2. **`kora_domain` never imports Django or DRF.** It receives plain values or dataclasses and
   returns decisions. Apps translate between ORM models and domain objects.
3. Dependencies point **one way**: apps → `kora_domain`. Never `kora_domain` → apps.
4. The rule is enforced automatically: `Core.tests.DomainPurityTests` parses every file in
   `kora_domain/` and fails CI if it imports `django`, `rest_framework` or a similar package.

## Consequences

**Positive**
- Router and state-machine tests run in milliseconds with plain `unittest`, with no test
  database.
- The same router code is used by the API, the worker and experiment scripts, so
  experiments measure exactly what production runs.
- Platform concerns (`Core`) don't mix with identity code (`Accounts`).

**Negative**
- Some mapping code is needed between Django models and domain objects.
- Developers must remember the boundary. The automated test catches mistakes.

## Note on naming

The F0 guide suggested `config/`, `apps/core/`, `apps/accounts/` and `kora/domain/`. We
keep the existing `SimpleApp` project layout instead, because the `Accounts` app and its
migrations already exist and work. The same separation is achieved with `Core`,
`Accounts` and `kora_domain`.
