# AGENTS.md — pacer-fastapi

Pacer (FastAPI) is a Python FastAPI application using SQLAlchemy 2.0 (sync), Alembic, and Jinja2 templates for server-side rendered course management.

## Technology Stack

- **Framework**: FastAPI 0.115+
- **Language**: Python 3.12+ (type hints required on all new functions)
- **Database**: SQLAlchemy 2.0 (sync) + SQLite
- **Migrations**: Alembic
- **Templates**: Jinja2
- **Auth**: itsdangerous session cookies + passlib bcrypt
- **Package Manager**: uv

## Essential Commands

```bash
uv run uvicorn app.main:app --reload    # Dev server (port 8000)
uv run alembic upgrade head             # Apply migrations
uv run alembic revision --autogenerate -m "description"  # New migration
uv run mypy app                         # Type check
uv run ruff check app                   # Lint
uv run ruff check --fix app             # Lint + auto-fix
uv run ruff format app                  # Format
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `sqlite:///./pacer.db` | SQLAlchemy connection string |
| `SESSION_SECRET` | dev fallback | Cookie signing key (required in prod) |

## Validation Checklist

Before committing, both must pass:

```bash
uv run mypy app
uv run ruff check app
```

## Project Structure

```
pacer-fastapi/
├── app/
│   ├── main.py           # App init, middleware, router registration
│   ├── models.py         # SQLAlchemy ORM models (all tables)
│   ├── auth.py           # Session management (sign/verify cookies)
│   ├── deps.py           # FastAPI Depends() providers
│   ├── services/
│   │   ├── progress.py   # ProgressCalculator
│   │   └── activity.py   # log_activity()
│   ├── routers/          # HTTP route handlers (thin)
│   └── templates/        # Jinja2 templates
├── alembic/              # Migration scripts
├── alembic.ini
└── static/css/           # Shared stylesheet
```

## Key Patterns

### Thin Routers with Dependency Injection

Business logic lives in `app/services/`. Routers receive dependencies via `Depends()` and call services.

```python
@router.get("/{slug}/")
def course_detail(
    request: Request,
    course: Course = Depends(get_course),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    statuses = ProgressCalculator(db, course).get_statuses_for_user(user.id)
    return templates.TemplateResponse("courses/detail.html", {
        "request": request,
        "course": course,
        "statuses": statuses,
        "flash": consume_flash(request),
    })
```

### POST-Redirect-GET

All mutations redirect after success. Flash messages live in a signed cookie and are consumed on the next request.

```python
@router.post("/{slug}/enroll")
def enroll(
    slug: str,
    response: Response,
    course: Course = Depends(get_course),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    service.enroll(db, course, user)
    response.set_cookie("flash", "Enrolled successfully.")
    return RedirectResponse(f"/courses/{slug}/", status_code=303)
```

### SQLAlchemy — Avoiding N+1

Use `selectinload` or `joinedload` for relations needed in a view.

```python
from sqlalchemy.orm import selectinload

course = (
    db.query(Course)
    .options(
        selectinload(Course.course_runs),
        selectinload(Course.units).selectinload(Unit.learning_goals),
    )
    .filter(Course.slug == slug)
    .first()
)
```

### Alembic Migrations

After adding or changing a SQLAlchemy model:

```bash
uv run alembic revision --autogenerate -m "add field to table"
uv run alembic upgrade head
```

Always review the generated migration before applying — autogenerate misses some changes (e.g. column type changes on SQLite).

### Type Hints

Required on all new functions. Use `from __future__ import annotations` at the top of every file.

```python
from __future__ import annotations

def get_statuses_for_user(self, user_id: int) -> list[UnitStatus]:
    ...
```

## Domain: Unit States

| Status         | CSS Class       | Condition                                      |
|----------------|-----------------|------------------------------------------------|
| Not yet due    | `status-grey`   | Due date is in the future, not started         |
| Overdue        | `status-red`    | Due date passed, not started                   |
| Behind         | `status-yellow` | Due date passed, started but not finished      |
| In progress    | `status-blue`   | Started, due date not yet passed               |
| Completed      | `status-green`  | Finished (on time or late)                     |

## Domain: Test States

| Status          | CSS Class        | Condition                                      |
|-----------------|------------------|------------------------------------------------|
| Not yet due     | `status-grey`    | Due date in future, not registered             |
| Overdue         | `status-red`     | Due date passed, not registered                |
| Registered      | `status-pending` | Registered, no result yet                      |
| Passed          | `status-passed`  | Test passed                                    |
| Failed          | `status-red`     | Test failed                                    |

## Domain: Participant Overview Status

| Status   | CSS Class      | Condition                                      |
|----------|----------------|------------------------------------------------|
| On track | `status-green` | Default state                                  |
| Behind   | `status-yellow`| 2+ units overdue OR 1+ test overdue            |
| At risk  | `status-red`   | 4+ units overdue OR 2+ tests overdue           |

## Domain: Scheduling Algorithm

Due week for unit i (0-indexed), N total units, T effective weeks:
- Sprint/Normal: `floor(i * T / N) + 1`
- Marathon: `ceil((i+1) * T / N)`

Effective weeks = total calendar weeks across enrolled course runs, minus excluded weeks. Due date = Sunday of that week in the relevant course run.

## Default Constants

- Sprint pace: 1 course run
- Normal pace: 2 course runs
- Marathon pace: 3 course runs
- Course run: 12 weeks, 6 test dates, no excluded weeks by default
- Standard course: 24 units, 6 tests

## Change Guidelines

- Make minimal, focused changes. Do not refactor unless asked.
- Match the style of surrounding code.
- No new dependencies without asking.
- No abstractions for one-time operations.
- No error handling for scenarios that can't happen.
- Login uses email address (not username).
- `activity_log` table is singular — verify `__tablename__` on any new models.
- Material choices UPPERCASE: `REQUIRED`, `OPTIONAL`, `VIDEO`, `BOOK`, etc.
- SQLAlchemy sync only — no `async`/`await` in the database layer.
- After any model change: generate and apply an Alembic migration before testing.

## The end-to-end suite depends on these markup hooks — do not rename them

The e2e suite drives this application through a real browser, and it finds things
by their structure. That structure is therefore a contract, not an implementation
detail. Change the behaviour freely; change these names and the suite goes blind:

| Hook | Used for |
|---|---|
| `form[action*="/enroll/"]`, `form[action*="/register"]`, `form[action*="/unregister/"]`, `form[action*="/logout"]`, `form[action*="/legal/consent"]` | the suite locates an action by the URL its form posts to |
| `select[name="test_id"]`, `input[type="email"]`, `input[type="password"]`, `input[type="number"]`, `input[type="checkbox"][name="consent"]` | form fields, located by name or type |
| `.status-passed`, `.status-registered`, `.status-green`, `.status-completed` | status badges |
| `.card`, `.alert`, `.messages` | containers and user-facing messages |

You are free to restyle, re-lay-out and rewrite these views. Keep the hooks.

This is a real constraint and worth being honest about: it means the suite pins
part of the page structure, not only the behaviour. Adding new markup is fine.
Renaming or removing the above is not — it will fail tests that have nothing to do
with what you changed.
