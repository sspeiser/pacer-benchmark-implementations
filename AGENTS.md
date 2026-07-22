# AGENTS.md — Pacer Architectures

> **This is the AI agent navigation guide.** It covers invariants, canonical schema, file locations, run commands, and change checklists. For project background, experiment rationale, and per-implementation divergences from idiomatic practice, see `README.md`.

Each subdirectory is an independent web application implementing the same Pacer feature set. **All implementations must stay feature-equivalent** — read the invariants below before making any change.

## What this repository is (and what it deliberately is not)

This repo holds the six implementations **at the baseline state only** (`v0.2.0`). It is a
clean restart: the first-generation repo (`resilient-architectures`) is frozen and archived as
the artifact for the benchmark-construction paper, together with its complete history of agent
runs. **Nothing from that history is carried over here** — no agent branches, no `runs/<run_id>`
tags, no previous spec implementations.

Two consequences worth internalising before you touch anything:

1. **Everything past the baseline is produced by measured runs, not by hand.** The experiment
   runner (`../pacer-experiments`) checks out a stack, gives an agent one specification, and
   archives whatever it produces on its own branch and immutable `runs/<run_id>` tag. Do not
   hand-implement a specification here to "get things moving" — that would contaminate the very
   thing being measured.
2. **`pacer-django` is not the reference implementation.** It was, in the first generation, and
   that turned out to be a measurement hazard: the acceptance suite silently encoded django's
   incidental markup, so behaviourally-correct builds in other stacks failed for cosmetic
   reasons. From the baseline onward django is **one stack among six, with no privileged
   status**. The "reference" for any (stack, specification) pair is the **full-access Opus build
   that passes the entire frozen suite** — produced by a measured run, recorded like any other.

## Sibling repositories

```
some-parent-dir/
├── pacer-architectures/    <- you are here (the code under test)
├── pacer-specifications/   <- specifications + the frozen Playwright acceptance suites
└── pacer-experiments/      <- the runner, harnesses, measurement and the protocol
```

## Implementations at a Glance

| Directory | Language | Framework | DB access | Auth |
|-----------|----------|-----------|-----------|------|
| `pacer-django/` | Python | Django 6.0 | ORM (Django) | Session + Django auth (no LTI) |
| `pacer-django-untyped/` | Python (no types) | Django 6.0 | ORM (Django) | Session + Django auth (no LTI) |
| `pacer-java/` | Java 21 | Spring Boot 3.3 | JPA/Hibernate | Spring Security sessions |
| `pacer-go/` | Go 1.22 | stdlib net/http | Raw SQL (database/sql) | HMAC cookie sessions |
| `pacer-next/` | TypeScript | Next.js 15 App Router | Prisma 6 | Auth.js v5 (Credentials) |
| `pacer-fastapi/` | Python 3.12 | FastAPI 0.115 | SQLAlchemy 2.0 (sync) | itsdangerous cookie sessions |

## Canonical Database Schema

All implementations use **identical table and column names**. Critical details:
- `activity_log` is **singular** (not `activity_logs`)
- Material category/type/skill-level values are **UPPERCASE** strings: `REQUIRED`, `OPTIONAL`, `VIDEO`, `BOOK`, `TEXT`, `ARTICLE`, `EXERCISE`, `QUIZ`, `WORKBOOK`, `OTHER`, `BASIC`, `INTERMEDIATE`, `EXPERT`
- Pace values are **lowercase**: `sprint`, `normal`, `marathon`
- `excluded_weeks` in `course_runs` is stored as a JSON string: `"[1,3,5]"`
- Passwords are bcrypt hashes (except Django original which uses PBKDF2)

## The Cross-Stack Invariants

When modifying any implementation, maintain these invariants:

1. **Same routes** — URL paths must match across all implementations
2. **Same schema** — Column names and types must stay identical
3. **Same business logic** — Especially the progress calculation algorithm (unit/test due dates and status)
4. **Same CSS classes** — Status badges, layout classes, etc. are identical across all implementations
5. **Same user-visible behavior** — Same validation rules, redirect behavior, flash message text

## How to Run Each Implementation

```bash
# Django (no LTI, typed)
cd pacer-django && uv run python manage.py runserver

# Django (no LTI, untyped)
cd pacer-django-untyped && uv run python manage.py runserver

# Java
cd pacer-java && ./mvnw spring-boot:run

# Go
cd pacer-go && go run .

# Next.js
cd pacer-next && npm run dev

# FastAPI
cd pacer-fastapi && uv run uvicorn app.main:app --reload
```

## Migrate Data

```bash
cd migrate
python3 migrate.py export --src ../pacer-django/db.sqlite3 --out export.json --reset-password testpass
python3 migrate.py import-db --json export.json --db ../pacer-go/pacer.db
```

## Key Business Logic (Progress Calculation)

The schedule algorithm (the hardest part to port) lives in:

| Implementation | File |
|---------------|------|
| Django (typed) | `pacer-django/courses/services/progress.py` |
| Django (untyped) | `pacer-django-untyped/courses/services/progress.py` |
| Java | `pacer-java/src/main/java/de/pacer/service/ProgressService.java` |
| Go | `pacer-go/services/progress.go` |
| Next.js | `pacer-next/src/lib/progress.ts` |
| FastAPI | `pacer-fastapi/app/services/progress.py` |

The algorithm distributes N units across T effective weeks (across K course runs). Due week for unit i (0-indexed):
- Sprint/Normal: `floor(i * T / N) + 1`
- Marathon: `ceil((i+1) * T / N)`

"Phantom weeks" are added when a user hasn't enrolled in all required course runs yet, to project the correct due week even without concrete dates.

## When Making Changes

**Adding a new implementation:**
1. Create the directory under `pacer-architectures/`
2. Port the progress algorithm exactly
3. Document divergences from idiomatic best practice in `README.md`
4. Add to the table at the top of this file

## Documentation Map

| File | Purpose |
|------|---------|
| `README.md` | Human-readable overview, design decisions, divergences |
| `AGENTS.md` | This file — agent navigation guide |
| `EXPERIMENT.md` | Full experiment design, open items, task list, LLM comparison plan |
| `pacer-django/AGENTS.md` | Django (no LTI, typed) — clean reference implementation |
| `pacer-django-untyped/AGENTS.md` | Django (no LTI, no type annotations) |
| `pacer-java/AGENTS.md` | Java/Spring-specific guidance |
| `pacer-go/AGENTS.md` | Go-specific guidance |
| `pacer-next/AGENTS.md` | Next.js/TypeScript-specific guidance |
| `pacer-fastapi/AGENTS.md` | FastAPI-specific guidance |
| `experiments/measure.py` | Collect codebase metrics (SLOC, token count, gzip, complexity) |
| `experiments/runner.py` | Experiment runner skeleton (Pi agent → test → archive) |
| `experiments/specs/` | Technology-agnostic change specifications (one .md per change) |
| `experiments/results.jsonl` | Aggregated results (one JSON line per completed run) |
| `../pacer-specifications/playwright/` | Playwright e2e suite + seed script (cross-implementation; lives in the sibling `pacer-specifications` repo) |
| `../pacer-specifications/specs/` | Technology-agnostic change specifications, one directory per change (sibling repo) |
