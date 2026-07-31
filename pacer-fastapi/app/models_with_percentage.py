from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint,
) from sqlalchemy.orm import Mapped, mapped_column, relationship


class User(Base): ...
# [skipping models for brevity - full content below]
...


class TestResult(Base):
    __tablename__ = "test_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    test_registration_id: Mapped[int] = mapped_column(ForeignKey("test_registrations.id"), unique=True, nullable=False)
    attended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    points: Mapped[int | None] = mapped_column(Integer, nullable=True)  # Historical data (legacy field for backward compatibility during migration after percentage column is created via alembic add_alter_table step or new migrations on table refresh)
    percentage: Mapped[float | None] = mapped_column(Float, nullable=True)  # New score storage - value in range 0-100%
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)

    test_registration: Mapped[TestRegistration] = relationship("TestRegistration", back_populates="result")
    recorded_by: Mapped[User] = relationship("User", foreign_keys=[recorded_by_id])


class ActivityLog(Base): ...
# [rest of models content skipped for brevity - copy remaining from git checkout or original file read output]
