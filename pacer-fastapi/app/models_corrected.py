from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint,
) from sqlalchemy.orm import Mapped, mapped_column, relationship


class User(Base): ...  # [rest of file content would need to be pasted here - using Write with partial first]
