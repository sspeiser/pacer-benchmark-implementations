# Pacer Architectures

> **For AI agents:** see `AGENTS.md` for navigation, invariants, canonical schema details, and change checklists.

This repository contains **functionally equivalent implementations** of the same web application ("Pacer"), written in different tech stacks. The purpose is to study how well LLMs can maintain, extend, and debug code across different programming environments.

## The Application

**Pacer** is a course management system used to track self-paced learners through a university course. Key features:

- Participants enroll in course runs at one of three pace levels (Sprint/Normal/Marathon)
- Units and tests have calculated due dates based on pace and enrolled course runs
- Learning goals must be achieved before a unit can be marked complete
- Instructors manage access, track participant progress, record test results, and generate test date schedules
- Privacy consent middleware gates access for GDPR compliance

The application has ~30 routes, 17 database tables, and non-trivial business logic (the schedule/due-date calculation in `services/progress.*`).


## Key Design Decisions

These decisions were made to ensure the comparison is fair and unbiased:

### 1. Identical database schema
All implementations use the **exact same table and column names**. This makes the migration trivial and rules out schema differences as a variable. Notable: `activity_log` is singular (matches Django's `Meta.db_table`); material category/type/skill-level values are stored UPPERCASE.

### 2. Identical CSS
All implementations serve the same `app.css`. Visual appearance is pixel-identical. This removes UI differences as a confounding factor.

### 3. Same progress calculation algorithm
The schedule/due-date algorithm (from `pacer-django/courses/services/progress.py`) was ported to each stack. The algorithm is non-trivial (excluded weeks, phantom weeks for missing runs, ceil vs floor depending on pace) and is the most likely place for subtle divergence.

### 4. Same URL structure
All implementations use the same URL patterns (`/courses/{slug}/units/{n}/`, etc.) so that any redirect logic or link generation in the tests works uniformly.

### 5. Same feature set
LTI integration was excluded from non-Django implementations (it's a university-specific protocol integration, not core app logic). All other features are present in all implementations.

### 6. Idiomatic code within each stack
Within the constraints above, each implementation follows the conventions natural to its stack. The goal is "what a senior developer in that ecosystem would write", not a mechanical translation.

## Per-Implementation Divergences from Idiomatic Best Practice

These are intentional compromises made for cross-stack harmony:

### Django (`pacer-django/`, `pacer-django-untyped/`)
- **No LTI** — LTI integration was excluded for cross-stack comparability.
- `pacer-django/` uses typed Python (mypy) — most Django projects don't bother. Retained from the original.
- `pacer-django-untyped/` is the same codebase with all type annotations removed — one of the experiment variables.

### Java (`pacer-java/`)
- **SQLite instead of PostgreSQL** — Spring Boot + Hibernate + SQLite is unusual. Production Java apps use PostgreSQL. Chosen for schema parity.
- **`ddl-auto=update`** instead of Flyway/Liquibase — shortcuts migrations for the experiment. A real project would use Flyway.
- **Synchronous Servlet model** — Spring WebFlux (reactive) would be "more modern", but sync is more comparable to the other stacks.
- **Thymeleaf** instead of a React/Vue SPA — chosen for server-side rendering parity with Django/Go/FastAPI.

### Go (`pacer-go/`)
- **Standard library only** — `net/http` with Go 1.22 path parameters. For a production app of this complexity, [chi](https://github.com/go-chi/chi) or Echo would be more idiomatic.
- **Raw SQL** via `database/sql` — production Go apps of this size would likely use [sqlc](https://sqlc.dev/) (type-safe query generation) or [ent](https://entgo.io/). Raw SQL is the most transparent but also most verbose.
- **HMAC session cookies** — simpler than database-backed sessions but still widely used. Gorilla sessions would be the community choice.
- **Synchronous handler style** — no goroutine-per-request concurrency tricks, just vanilla `ServeHTTP`. Comparable to Django's sync model.

### Next.js (`pacer-next/`)
- **Server Components + Server Actions only** — mutations use Server Actions (full page reload after POST) rather than client-side state + API routes. This makes the architecture closer to Django/Go/FastAPI (traditional server-rendered), but it's not how most Next.js apps are built in practice.
- **No Tailwind** — custom CSS for visual parity. Tailwind is the de-facto standard for Next.js projects.
- **Full page reloads** — no optimistic UI updates, no client-side routing after mutations. Chosen for comparability.
- **SQLite** — Next.js apps typically use a hosted database (Vercel Postgres, PlanetScale, Supabase). SQLite is unusual in a Next.js context.
- **`bcryptjs`** — pure-JS bcrypt. Slower than native but avoids native build issues.

### FastAPI (`pacer-fastapi/`)
- **Sync SQLAlchemy** instead of async — FastAPI is designed for async-first code. Using `AsyncSession` would be more idiomatic but complicates comparison. The synchronous mode runs in a thread pool internally.
- **Jinja2 templates** — FastAPI is almost exclusively used as an API backend (returning JSON). Using it as a template server is unusual but valid and makes it comparable to Django.
- **itsdangerous session cookies** — FastAPI has no built-in session; itsdangerous is a reasonable choice but python-jose/JWT would be more typical for FastAPI APIs.
- **No background tasks** — FastAPI's `BackgroundTasks` could be used for activity logging, but sync logging is used for simplicity.

