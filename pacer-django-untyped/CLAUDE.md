# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Quick Reference

```bash
uv run python manage.py runserver           # Dev server
uv run python manage.py migrate             # Apply migrations
uv run python manage.py test                # Run tests
uv run ruff check accounts courses          # Lint
uv run ruff check --fix accounts courses    # Auto-fix lint
uv run ruff format accounts courses         # Format
uv run python manage.py createsuperuser     # Create admin user
uv run python manage.py create_test_data    # Seed test data
uv run python manage.py import_course <file> # Import course from file
```

**Validation before committing**: `ruff check` + `manage.py test` must both pass.

## Architecture Overview

Django 6.0 app for managing courses, learning units, and participant progress. Server-side rendering with Django templates and HTMX. **No type annotations anywhere** — matching the surrounding style IS the correct style here.

### Core Apps

- **courses/** — Core domain: models (Course, Unit, Test, CourseRun, etc.), views, service layer (`services/`), templates
- **accounts/** — Custom User model (`accounts.User`, extends AbstractUser with required email), auth views, login/profile
- **legal/** — Privacy consent middleware and views (impressum, datenschutz)
- **config/** — Django settings, root URL conf

### Key Patterns

**Service layer**: Business logic lives in `courses/services/` (activity.py, progress.py). Views stay thin — delegate to services for calculations, multi-model operations, or reusable logic.

**Access control via `@with_course_context` decorator**: Wraps course views with permission checking in one step:
```python
@login_required
@with_course_context()  # require_access=True by default
def course_detail(request, slug, ctx=None):
    # ctx.course, ctx.is_instructor, ctx.is_participant, ctx.pace available

@login_required
@with_course_context(require_instructor=True)
def edit_course(request, slug, ctx=None):
    ...
```
The `ctx` object: `course`, `course_user`, `is_instructor`, `is_participant`, `has_course_access`, `pace`, `is_staff`, `is_superuser`.

**Authorization**: Staff and superusers have full access everywhere. Course-level roles come from `CourseUser` (many-to-many through table with `is_participant` / `is_instructor` flags).

### Model Relationships (quick reference)

- `Course` ←→ `Unit`, `Test` (ForeignKey, `related_name=units/tests`)
- `CourseRun` → `Course`, has `test_dates`, `enrollments`
- `CourseRunEnrollment` → `User`, `CourseRun` (participant enrollment in a specific run)
- `CourseUser` → `User`, `Course` (role: participant/instructor at course level)
- `UnitProgress` → `User`, `Unit` (started_at, finished_at)
- `TestRegistration` → `User`, `Test`, `TestDate` (one test date per registration)
- `TestResult` → `TestRegistration` (OneToOne: attended, score, passed)
- `LearningGoalProgress` → `User`, `LearningGoal` (achieved_at)

### Template Structure

```
courses/templates/
├── base.html              # Root template: header, sidebar toggle, footer
├── courses/
│   ├── course_base.html   # Course pages extend this
│   ├── course_list.html   # Browse courses
│   ├── course_overview.html
│   ├── course_units.html  # Units with progress/status
│   ├── course_tests.html  # Tests with registration options
│   ├── unit_detail.html
│   ├── instructor_dashboard.html
│   ├── participant_overview.html
│   ├── create_test_dates.html
│   └── ... (others)
├── partials/
│   └── sidebar.html       # Nav sidebar, included in base
```

Base template provides: app-header (logo, nav links, user menu), sidebar inclusion, app-main `<main>`, footer with legal links. Course pages use `course_base.html` which adds the tab navigation bar.

**Static CSS**: Centralized at `static/css/app.css`. No inline styles — add classes only when needed for reuse or state.

### URL Naming Convention

URLs are namespaced under `courses:verb_noun` pattern. Key ones:
```python
# Courses
path('', views.course_list, name='list')
path('<slug:slug>/', views.course_detail, name='detail')
path('<slug:slug>/units/', views.course_units, name='units')
path('<slug:slug>/tests/', views.course_tests, name='tests')

# Instructor
path('<slug:slug>/instructor/', instructor_views.instructor_dashboard, name='instructor_dashboard')
path('<slug:slug>/instructor/overview/', ..., name='participant_overview')
```
In templates: `{% url 'courses:detail' course.slug %}`.

### Domain States (status enums and CSS classes)

**Unit status**: NOT_YET_DUE (grey), OVERDUE (red), IN_PROGRESS (blue), BEHIND (yellow), COMPLETED/COMPLETED_LATE (green). Use `get_FOO_display()` in templates for human-readable choices.

**Test status**: NOT_YET_DUE (grey), OVERDUE (red), REGISTERED_NOT_GRADED (pending), PASSED_ON_TIME/LATE (green), FAILED (red).

**Participant overview**: On track (green), Behind (yellow), At risk (red) — thresholds: 2+ units overdue OR 1+ test overdue → yellow; 4+ units overdue OR 2+ tests overdue → red.

### Important Constraints

- **No type annotations**: Not even `from __future__ import annotations` or `TYPE_CHECKING`. Plain classes with `__init__` (never `@dataclass`).
- **N+1 prevention**: Always use `select_related()` for ForeignKey and `prefetch_related()` for reverse relations. The codebase has many examples using `Prefetch(..., to_attr=...)` pattern.
- **Custom User model**: `AUTH_USER_MODEL = "accounts.User"` — references to User should import from `settings.AUTH_USER_MODEL` or use `get_user_model()`.
- **Auth backends**: Both `EmailBackend` (login by email) and `ModelBackend` are available.
- **Timezone**: UTC enabled (`USE_TZ = True`), timezone `Europe/Berlin`. Dates formatted as `d.m.Y`, times as `H:i`.

### Test Data & Fixtures

Management commands: `create_test_data` seeds realistic test data; `import_course <file>` imports a course from an external file. Database is SQLite at `db.sqlite3`.

### E2E/Acceptance Test Markup Hooks (DO NOT RENAME)

The e2e suite drives the app through a real browser and locates elements by:
- `form[action*="/enroll/"]`, `form[action*="/register"]`, `form[action*="/unregister/"]`, `form[action*="/logout"]` — action forms
- `select[name="test_id"]`, `input[type="email/password/number"]` — form fields
- `.status-passed`, `.status-registered`, `.status-green`, `.status-completed` — badges
- `.card`, `.alert`, `.messages` — containers

Adding new markup is fine; renaming these is not.
