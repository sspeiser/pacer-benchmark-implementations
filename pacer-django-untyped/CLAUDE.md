# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

**Pacer** — a Django 6.0 web application for managing courses, learning units, participant progress, and assessments. Server-side rendering with Django templates + HTMX. SQLite database. No type annotations anywhere (by design).

## Quick commands

```bash
uv run python manage.py runserver           # Dev server
uv run python manage.py migrate             # Apply migrations
uv run python manage.py createsuperuser     # Admin user
uv run python manage.py shell               # Interactive Django shell
uv run ruff check accounts courses          # Lint (before committing)
uv run ruff check --fix accounts courses    # Lint + auto-fix
uv run ruff format accounts courses         # Format
uv run python manage.py test                # Run tests
uv run python manage.py test courses        # Run course tests only
```

## Top-level structure

```
pacer-django-untyped/
├── config/settings.py          # Django settings (INSTALLED_APPS, DB, middleware)
├── config/urls.py              # Root URL conf — routes to accounts/, courses/, legal/
├── accounts/                   # User auth, login, backend registration hook
│   ├── views.py                # Login view
│   ├── urls.py                 # /accounts/ login route
│   ├── backends.py             # Custom auth backend (registers new users on first login)
│   └── admin.py
├── courses/                    # Core domain — models, views, services, templates
│   ├── models.py               # All domain models (see Domain Model below)
│   ├── views.py                # Participant-facing views: detail, unit view, progress, tests
│   ├── instructor_views.py     # Instructor-facing views: overview, enrollments
│   ├── context.py              # CourseContext class (loaded course + permission flags)
│   ├── decorators.py           # @with_course_context decorator — use on all course views
│   ├── forms.py                # Forms (enrollment, unit start/finish, test registration, etc.)
│   ├── services/               # Service layer (business logic)
│   │   ├── activity.py         # log_activity helper
│   │   └── progress.py         # ProgressCalculator — the core scheduling/status algorithm
│   ├── templatetags/course_extras.py  # Custom template tags
│   ├── admin.py                # Django admin registrations for all models
│   └── templates/courses/      # HTML templates
├── legal/                      # Privacy consent middleware + views
│   ├── middleware.py           # Enforces legal consent before allowing access
│   ├── views.py                # Consent form view
│   ├── forms.py                # Consent form
│   └── models.py               # ConsentLog model
├── static/css/                 # Global CSS
└── courses/management/commands/create_test_data.py  # Management command for dev test data
```

## URL routing (application-level)

Key URLs in `courses/urls.py`:

| Path pattern | View | Purpose |
|---|---|---|
| `<slug:slug>/` | `course_detail` | Course overview + list of runs |
| `<slug:slug>/units/` | `units_overview` | All units for a run |
| `<slug:slug>/units/<int:unit_id>/` | `unit_detail` | Single unit view |
| `<slug:slug>/tests/` | `tests_overview` | All tests for a run |
| `<slug:slug>/progress/` | `participant_progress` | Participant's progress page |
| `<slug:slug>/overview/` | `instructor_overview` | Instructor dashboard |
| `<slug:slug>/enrollments/` | `run_enrollments` | Run-level participant management |

Participant actions use HTMX POST forms:
- Enroll in a run: `form[action*="/enroll/"]`
- Start unit: `/units/<id>/start/`
- Finish unit: `/units/<id>/finish/`
- Register test: `/tests/<test_id>/register/` / unregister
- Record result: instructor-side POST

## Domain model (high-level relationships)

```
Course ─1──* CourseUser (M2M via join table, role flags)
   │           ├─ is_participant, is_instructor
   │           └─ pace: sprint/normal/marathon
   │
   ├─1──* Unit (learning content)
   │     ├─1──* LearningGoal
   │     └─1──* Material
   │
   ├─1──* Test (assessments, linked to after_unit)
   │
   ├─1──* CourseRun (semester/session, has status: active/completed/demo)
   │     ├─ enrollment_open flag
   │     └─1──* TestDate (scheduling events)
   │           └─* TestRegistration (who registered for which test on which date)
   │                 └─1──1 TestResult (pass/fail/score)
   │
   └─1──* CourseRunEnrollment (per-participant per-run enrollment, ordered by sequence)

UnitProgress (user + unit, started_at / finished_at)
LearningGoalProgress (user + learning_goal, achieved_at)
ActivityLog (user + course + activity_type + entity)
```

## Key patterns

### Service layer

Put complex business logic in `courses/services/`, keep views thin. The main service is `ProgressCalculator` in `services/progress.py`.

### CourseContext + @with_course_context decorator

Every course view uses `@with_course_context()` — it loads the course and checks permissions in one shot. Always decorate instructor/participant course views with this.

```python
@login_required
@with_course_context()  # require_access=True by default
def some_view(request, slug, ctx=None):
    # ctx.course, ctx.is_instructor, ctx.is_participant, ctx.pace, ctx.has_course_access
    ...
```

### ProgressCalculator (the heart of the scheduling/status logic)

Located in `courses/services/progress.py`. Key methods:

- `get_statuses_for_user(user)` → list of `UnitStatusResult` for all units
- `get_test_statuses_for_user(user)` → list of `TestStatusResult` for all tests
- `get_instructor_overview()` → list of `ParticipantOverviewRow` (dashboard table)
- `get_students_not_enrolled_in_new_runs()` → finds participants who need to be invited to the next run
- `_build_schedule(pace, user/runs)` → maps unit_id → due_date based on pace level

The scheduling algorithm:
- Sprint/Normal: `floor(i * T / N) + 1` (due week for unit i, total units N, effective weeks T)
- Marathon: `ceil((i+1) * T / N)` — more generous per-unit allocation
- Effective weeks = total calendar weeks across enrolled course runs minus excluded weeks

### Unit/Test status enums

`UnitStatus`: NOT_YET_DUE, NOT_STARTED (Overdue), IN_PROGRESS, BEHIND, COMPLETED, COMPLETED_LATE
`TestStatus`: NOT_YET_DUE, OVERDUE, REGISTERED_NOT_GRADED, PASSED_ON_TIME, PASSED_LATE, FAILED
`ParticipantStatus`: GREEN (On track), YELLOW (Behind), RED (At risk)

Each enum has `.css_class` and `.label` properties for template use.

### N+1 prevention

Always use `select_related()` for ForeignKey and `prefetch_related()` for reverse relations. The service layer code is a good reference for the pattern (see `_build_schedule`, `get_participant_overview`, `get_instructor_overview`).

## Templates layout

All templates live in `courses/templates/courses/`:
- `course_detail.html` — course overview page
- `units_overview.html` — list of units with status badges
- `unit_detail.html` — single unit with start/finish buttons
- `tests_overview.html` — list of tests with registration/results
- `progress.html` — participant's own progress tracker
- `instructor_overview.html` — instructor dashboard (participant table)
- `run_enrollments.html` — per-run enrollment management

## CourseRun.Status values

| Value | Display name | Meaning |
|---|---|---|
| `active` | Active | Currently running |
| `completed` | Completed | Finished, no more enrollments expected |
| `demo` | Demo | Test/demo environment (not a genuine participant run) |

## Testing

- Unit tests live in `courses/tests.py` and `accounts/tests.py` and `legal/tests.py`
- Run all: `uv run python manage.py test`
- Run specific app: `uv run python manage.py test courses`
- Test data seeding: `uv run python manage.py create_test_data`

## Validation before committing

Both must pass:
```bash
uv run ruff check accounts courses
uv run python manage.py test
```

## Domain: Overview status thresholds

| Status | CSS class | Condition |
|---|---|---|
| On track | `status-green` | Default |
| Behind | `status-yellow` | 2+ units overdue OR 1+ test overdue |
| At risk | `status-red` | 4+ units overdue OR 2+ tests overdue |

## Domain: Scheduling constants (defaults)

- Sprint pace → 1 course run
- Normal pace → 2 course runs
- Marathon pace → 3 course runs
- Course run → 12 weeks, 6 test dates, no excluded weeks by default
- Standard course → 24 units, 6 tests

## Code style notes

- No type annotations anywhere (by design) — don't add them
- Use `get_FOO_display()` in templates for human-readable choices
- Plain classes with `__init__` instead of `@dataclass` (dataclasses require annotations)
- Minimal CSS, centralized in `static/css/`
- Prefer semantic HTML over class-heavy divs
- One file per view/model/service; thin views delegate to services
