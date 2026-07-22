# pacer-django

Django 6.0 implementation of Pacer — a course management system for tracking learning progress at different pace levels. This is the clean reference implementation (no LTI).

## Quick Start

Requires Python 3.12+ and [uv](https://github.com/astral-sh/uv).

```bash
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Admin interface: http://127.0.0.1:8000/admin/

## Tech Stack

- Django 6.0
- SQLite
- Django templates + HTMX
- mypy (type checking) + ruff (lint/format)
- uv (package manager)

## Project Structure

```
pacer-django/
├── accounts/     # User auth and management
├── courses/      # Core domain: models, views, services, templates
├── legal/        # Privacy consent middleware and views
├── config/       # Django settings, root URL conf
└── static/       # Global CSS
```

## Divergences from Idiomatic Django

- All business logic in `courses/services/` (not in models or views)
- `CourseContext` plain class + `@with_course_context` decorator replaces `get_object_or_404` patterns
- Full mypy coverage with `from __future__ import annotations` and `TYPE_CHECKING` guards
- SQLite only — no PostgreSQL migration tooling included
