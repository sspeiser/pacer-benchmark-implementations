# AGENTS.md — pacer-django-untyped

Pacer is a Django 6.0 web application for managing courses, learning units, and participant progress. Server-side rendering with Django templates and HTMX.

**This codebase deliberately carries no type annotations.** Do not add them — no parameter types, no return types, no variable annotations, no `from __future__ import annotations`, no `TYPE_CHECKING` blocks. Code that follows the surrounding style is correct code here.

## Technology Stack

- **Framework**: Django 6.0 with Python 3.12+
- **Database**: SQLite
- **Package Manager**: uv
- **Linting/Formatting**: ruff (no mypy — no type annotations)

## Essential Commands

```bash
uv run python manage.py runserver           # Dev server
uv run python manage.py makemigrations      # Create migrations
uv run python manage.py migrate             # Apply migrations
uv run python manage.py createsuperuser     # Create admin user
uv run python manage.py shell               # Django shell
uv run ruff check accounts courses          # Lint
uv run ruff check --fix accounts courses    # Lint + auto-fix
uv run ruff format accounts courses         # Format
uv run python manage.py test                # Run tests
```

## Validation Checklist

Before committing, both must pass:

```bash
uv run ruff check accounts courses
uv run python manage.py test
```

## Project Structure

```
pacer-django-untyped/
├── accounts/          # User management
├── courses/           # Core domain (models, views, services)
│   ├── models.py
│   ├── views.py
│   ├── instructor_views.py
│   ├── context.py           # CourseContext class
│   ├── decorators.py        # @with_course_context
│   ├── forms.py
│   ├── services/
│   │   ├── activity.py
│   │   └── progress.py      # Progress calculation algorithm
│   └── templates/
├── legal/             # Privacy consent (forms, views, middleware)
├── config/            # Django settings, root URLs
└── static/            # Global static files
```

## Key Patterns

### Service Layer

Business logic lives in `courses/services/`, views stay thin. Use for complex calculations, multi-model operations, or reusable logic.

```python
# views.py — thin view
from .services import ProgressCalculator

def participant_progress(request, slug, ctx=None):
    calc = ProgressCalculator(ctx.course)
    statuses = calc.get_statuses_for_user(request.user)
    return render(request, "courses/progress.html", {"statuses": statuses})
```

### CourseContext

Use `@with_course_context` for all course views. It loads the course from the slug and checks permissions in a single query.

```python
@login_required
@with_course_context()  # require_access=True by default
def course_detail(request, slug, ctx=None):
    # ctx.course, ctx.is_instructor, ctx.is_participant, ctx.pace available
    ...

@login_required
@with_course_context(require_instructor=True)
def edit_course(request, slug, ctx=None):
    ...
```

`CourseContext` provides: `ctx.course`, `ctx.course_user`, `ctx.is_instructor`, `ctx.is_participant`, `ctx.has_course_access`, `ctx.pace`, `ctx.is_staff`, `ctx.is_superuser`.

In templates: `{% if ctx.is_instructor %}`.

### No Type Annotations

Do NOT add type hints of any kind:
- No parameter annotations: `def f(x):` not `def f(x: int):`
- No return types: `def f():` not `def f() -> None:`
- No variable annotations: `x = []` not `x: list[int] = []`
- No `from __future__ import annotations`
- No `TYPE_CHECKING` blocks
- No `@dataclass` (uses field annotations) — use plain classes with `__init__`

```python
# Plain class instead of @dataclass
class UnitStatusResult:
    def __init__(self, unit_id, unit_number, unit_title, status, due_date=None):
        self.unit_id = unit_id
        self.unit_number = unit_number
        self.unit_title = unit_title
        self.status = status
        self.due_date = due_date
```

### N+1 Prevention

Always use `select_related()` for ForeignKey and `prefetch_related()` for reverse relations:

```python
unit = Unit.objects.select_related('course').prefetch_related('learning_goals', 'materials').get(...)
```

### HTML/CSS

Minimal, centralized CSS in `static/css/`. No inline styles. Prefer semantic HTML (`<article>`, `<section>`, `<nav>`) over class-heavy divs. Add classes only when needed for reuse or state.

### URLs

```python
# courses/urls.py
app_name = 'courses'
urlpatterns = [
    path('<slug:slug>/', views.course_detail, name='detail'),
]
# In templates:
# <a href="{% url 'courses:detail' course.slug %}">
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
- No comments/docstrings on unchanged code.
- No abstractions for one-time operations.
- No error handling for scenarios that can't happen.
- Use `get_FOO_display()` in templates for human-readable choices.
- Admin site at `/admin/`.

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
