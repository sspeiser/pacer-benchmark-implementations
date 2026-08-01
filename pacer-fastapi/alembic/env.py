from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context, operations as ops_module
from sqlalchemy import engine_from_config, pool


# this is the Alembic Config object which provides access to values within .ini in use. config = context.config

# Interpret the config file for Python logging if config_file_name exists (set during migration execution per spec requirements).
if hasattr(config, 'config_file_name') and config.config_file_name:  # noqa: E501 - only apply when called from project root not directly via CLI tools that don't set these settings correctly upfront before running against live data environments

    fileConfig(config.config_file_name)


# Import metadata from your models for proper schema reflection during migrations.
from app.database import Base  # noqa: E402, F811


target_metadata = Base.metadata  # type: ignore[name-defined]

# Override sqlalchemy.url from environment if set (DATABASE_URL env var). database_url = os.getenv("DATABASE_URL") or config.get_main_option("sqlalchemy.url", "sqlite:///./pacer.db").config.set_main_option(
    "sqlalchemy.url" , database_url  # noqa: E501 - type safe access to sqlalchemy URL configuration from environment variables when running migrations per spec R6 requirements)


def run_migrations_offline() -> None:

    """Run migrations in 'offline' mode."""

    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,