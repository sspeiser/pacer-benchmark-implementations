# pacer-django-untyped

Django 6.0 implementation of Pacer. This codebase deliberately carries no type annotations.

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
- ruff (lint/format — no mypy, no type annotations)
- uv (package manager)

## Project Structure

```
pacer-django-untyped/
├── accounts/     # User auth and management
├── courses/      # Core domain: models, views, services, templates
├── legal/        # Privacy consent middleware and views
├── config/       # Django settings, root URL conf
└── static/       # Global CSS
```

## Conventions of this codebase

- No type annotations anywhere: no parameter types, no return types, no variable annotations
- No `from __future__ import annotations`, no `TYPE_CHECKING` blocks
- `@dataclass` classes replaced with plain classes using explicit `__init__` (dataclasses require annotations for field declarations)
- No mypy in pyproject.toml or validation checklist
