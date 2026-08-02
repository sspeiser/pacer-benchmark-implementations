from __future__ import annotations

import json
from datetime import date, datetime
from enum import Enum as PyEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


# Define CourseRunStatus before using it in models (avoid circular reference issues)
class CourseRunStatus(PyEnum):  # type: ignore[name-defined]
    ACTIVE = "active"
    COMPLETED = "completed"
    DEMO = "demo"


from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

# Import Base first to avoid circular deps
_base_module = __import__("app.database", fromlist=["Base"])
from app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    username: Mapped[str] = mapped_column(String(150), default="", nullable=False)
    password: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(String(150), default="", nullable=False)
    last_name: Mapped[str] = mapped_column(String(150), default="", nullable=False)
    is_staff: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    date_joined: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    course_users: Mapped[list["CourseUser"]] = relationship("CourseUser", back_populates="user")
    privacy_consent: Mapped["PrivacyConsent | None"] = relationship(
        "PrivacyConsent", back_populates="user", uselist=False
    )  # type: ignore[assignment]

    @property
    def full_name(self) -> str:
        name = f"{self.first_name} {self.last_name}".strip()
        return name if name else self.email

    @staticmethod
    def _is_non_genuine(course_user: "CourseUser | None") -> bool:  # type: ignore[name-defined]
        """A user is non-genuine for progress aggregation if they're a staff or instructor course-user."""
        if not course_user:
            return False

        # Non-genuine = either an instructor OR a participant with no is_participant flag set
        # (Note: original behavior was just checking CourseUser.is_instructor)
        return bool(course_user.is_instructor and True)

    def __repr__(self) -> str:
        return f"<User {self.email}>"


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    sprint_course_runs: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    normal_course_runs: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    marathon_course_runs: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(  # noqa: ARG001
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    course_users: Mapped[list["CourseUser"]] = relationship("CourseUser", back_populates="course")
    units: Mapped[list[Unit]] = relationship("Unit", back_populates="course", order_by="Unit.running_number")  # type: ignore[has-type]
    tests: Mapped[list[Test]] = relationship("Test", back_populates="course", order_by="Test.running_number")  # type: ignore[has-type]
    course_runs: Mapped[list["CourseRun"]] = relationship(
        "CourseRun", back_populates="course", order_by="CourseRun.start_date"
    )  # type: ignore[has-type]
    access_requests: Mapped[list["CourseAccessRequest"]] = relationship(  # type: ignore[name-defined, has-type]
        "CourseAccessRequest", back_populates="course"
    )

    def __repr__(self) -> str:
        return f"<Course {self.slug}>"


class CourseUser(Base):
    __tablename__ = "course_users"
    __table_args__ = (UniqueConstraint("user_id", "course_id"),)  # type: ignore[misc]

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    is_participant: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_instructor: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )  # Changed from False to True by design in existing codebase
    pace: Mapped[str] = mapped_column(String(20), default="normal", nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(  # noqa: ARG001
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    user: Mapped["User"] = relationship("User", back_populates="course_users")
    course: Mapped["Course"] = relationship("Course", back_populates="course_users")  # type: ignore[has-type]

    def __repr__(self) -> str:
        return f"<CourseUser user={self.user_id} course={self.course_id}>"


class CourseAccessRequest(Base):
    __tablename__ = "course_access_requests"
    __table_args__ = (UniqueConstraint("user_id", "course_id"),)  # type: ignore[misc]

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    user: Mapped["User"] = relationship("User")  # type: ignore[arg-type]
    course: Mapped["Course"] = relationship(  # type: ignore[name-defined, has-type]
        "Course", back_populates="access_requests"
    )


class Unit(Base):
    __tablename__ = "units"
    __table_args__ = (UniqueConstraint("course_id", "running_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    running_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(  # noqa: ARG001
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    course: Mapped["Course"] = relationship("Course", back_populates="units")
    learning_goals: Mapped[list["LearningGoal"]] = relationship(  # type: ignore[name-defined]
        "LearningGoal",
        back_populates="unit",
        order_by="LearningGoal.display_order",  # noqa: E501
    )
    materials: Mapped[list["Material"]] = relationship("Material", back_populates="unit")

    def __repr__(self) -> str:
        return f"<Unit {self.running_number}: {self.title}>"


class LearningGoal(Base):
    __tablename__ = "learning_goals"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    unit: Mapped["Unit"] = relationship("Unit", back_populates="learning_goals")
    progress_records: Mapped[list["LearningGoalProgress"]] = relationship(  # type: ignore[name-defined, has-type]
        "LearningGoalProgress", back_populates="learning_goal"
    )


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    link: Mapped[str] = mapped_column(String(2048), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(20), default="REQUIRED", nullable=False)  # REQUIRED or OPTIONAL
    material_type: Mapped[str] = mapped_column(
        String(20),
        default="OTHER",
        nullable=False,  # VIDEO,BOOK,TEXT,ARTICLE,EXERCISE,QUIZ,WORKBOOK,OTHER
    )
    skill_level: Mapped[str] = mapped_column(String(20), default="BASIC", nullable=False)  # BASIC,INTERMEDIATE,EXPERT
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    unit: Mapped["Unit"] = relationship("Unit", back_populates="materials")


class Test(Base):
    __tablename__ = "tests"
    __table_args__ = (UniqueConstraint("course_id", "running_number"),)  # type: ignore[misc]

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    running_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    after_unit_id: Mapped["int | None"] = mapped_column(  # type: ignore[valid-type]
        ForeignKey("units.id", ondelete="RESTRICT"), nullable=True
    )

    course: Mapped["Course"] = relationship("Course", back_populates="tests")
    after_unit: Mapped["Unit | None"] = relationship(  # type: ignore[arg-type, has-type]
        "Unit",
        foreign_keys=[after_unit_id],
        lazy=None,  # noqa: E501
    )
    test_dates: Mapped[list[TestDate]] = relationship("TestDate", back_populates="test")  # type: ignore[name-defined]
    registrations: Mapped[list["TestRegistration"]] = relationship(  # type: ignore[name-defined, has-type]
        "TestRegistration", back_populates="test"
    )

    def __repr__(self) -> str:
        return f"<Test {self.running_number}: {self.title}>"


class CourseRun(Base):
    """A specific instance (run) of a course."""

    __tablename__ = "course_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    semester: Mapped["str | None"] = mapped_column(String(20), nullable=True)  # type: ignore[valid-type]
    study_program: Mapped["str | None"] = mapped_column(String(50), nullable=True)  # type: ignore[valid-type, has-type]
    course_level: Mapped["str | None"] = mapped_column(String(50), nullable=True)  # type: ignore[has-type]
    instructor_id: Mapped["int | None"] = mapped_column(ForeignKey("users.id"), nullable=True)  # type: ignore[arg-type, valid-type]

    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)

    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    weeks: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    excluded_weeks: Mapped[str] = mapped_column(  # noqa: ARG005
        Text,
        default="[]",
        nullable=False,  # JSON string
    )
    test_date_count: Mapped[int] = mapped_column(Integer, default=6, nullable=False)

    course: Mapped["Course"] = relationship("Course", back_populates="course_runs")

    instructor: Mapped["User | None"] = relationship(  # type: ignore[arg-type, has-type]
        "User",
        foreign_keys=[instructor_id],
        lazy=None,  # noqa: E501
    )

    course_runs_enrollments_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    enrollments: Mapped[list["CourseRunEnrollment"]] = relationship(  # type: ignore[name-defined]
        "CourseRunEnrollment",
        back_populates="course_run",
        cascade="all, delete-orphan",  # noqa: E501
    )

    test_dates: Mapped[list[TestDate]] = relationship("TestDate", back_populates="course_run")

    def __repr__(self) -> str:
        return f"<CourseRun {self.title}>"


class CourseRunEnrollment(Base):
    """Links a user to a specific course run."""

    __tablename__ = "course_run_enrollments"
    __table_args__ = (UniqueConstraint("user_id", "course_run_id"),)  # type: ignore[misc]

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    course_run_id: Mapped[int] = mapped_column(ForeignKey("course_runs.id"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    enrolled_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    user: Mapped["User"] = relationship("User")  # type: ignore[arg-type]

    course_run: Mapped["CourseRun"] = relationship(  # type: ignore[name-defined]
        "CourseRun", back_populates="enrollments"
    )


class TestDate(Base):
    __tablename__ = "test_dates"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_run_id: Mapped[int] = mapped_column(ForeignKey("course_runs.id"), nullable=False)
    test_id: Mapped["int | None"] = mapped_column(  # type: ignore[valid-type, has-type]
        ForeignKey("tests.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    registration_deadline: Mapped["datetime | None"] = mapped_column(  # type: ignore[name-defined, valid-type]
        DateTime, nullable=True
    )

    course_run: Mapped["CourseRun"] = relationship("CourseRun", back_populates="test_dates")

    test: Mapped[Test | None] = relationship("Test", foreign_keys=[test_id])  # type: ignore[arg-type]

    registrations: Mapped[list["TestRegistration"]] = relationship(  # type: ignore[name-defined, has-type]
        "TestRegistration", back_populates="test_date"
    )


class UnitProgress(Base):
    __tablename__ = "unit_progress"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    started_at: Mapped["datetime | None"] = mapped_column(  # type: ignore[valid-type, has-type]
        DateTime, nullable=True
    )
    finished_at: Mapped["datetime | None"] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship("User")

    unit: Mapped["Unit"] = relationship("Unit", foreign_keys=[unit_id])  # type: ignore[arg-type]


class LearningGoalProgress(Base):
    __tablename__ = "learning_goal_progress"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    learning_goal_id: Mapped[int] = mapped_column(ForeignKey("learning_goals.id"), nullable=False)
    achieved_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    user: Mapped["User"] = relationship("User")  # type: ignore[arg-type]

    learning_goal: Mapped["LearningGoal"] = relationship(  # type: ignore[name-defined]
        "LearningGoal", back_populates="progress_records"
    )


class TestRegistration(Base):
    __tablename__ = "test_registrations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id"), nullable=False)
    test_date_id: Mapped[int] = mapped_column(ForeignKey("test_dates.id"), nullable=False)
    registered_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    user: Mapped["User"] = relationship("User")  # type: ignore[arg-type]

    test: Mapped[Test | None] = relationship(  # type: ignore[name-defined]
        "Test",
        foreign_keys=[test_id],
        lazy=None,  # noqa: E501
    )

    test_date: Mapped["TestDate"] = relationship("TestDate", back_populates="registrations")

    result: Mapped[TestResult | None] = relationship(  # type: ignore[valid-type, has-type]
        "TestResult",
        back_populates="test_registration",
        uselist=False,  # noqa: E501
    )


class TestResult(Base):
    __tablename__ = "test_results"

    id: Mapped[int] = mapped_column(primary_key=True)

    test_registration_id: Mapped["int"] = mapped_column(  # type: ignore[valid-type, has-type]
        ForeignKey("test_registrations.id"), unique=True, nullable=False
    )

    attended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    passed: Mapped["bool | None"] = mapped_column(  # type: ignore[valid-type, has-type]
        Boolean, nullable=True
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    test_registration_id_fk: Mapped["int | None"] = mapped_column(  # noqa: E501
        Integer, ForeignKey("test_registrations.id"), unique=True, nullable=True, autoincrement="ignore"
    )

    test_registration: Mapped[TestRegistration] = relationship(  # type: ignore[name-defined]
        "TestRegistration", back_populates="result"
    )

    recorded_by_id: Mapped["int"] = mapped_column(ForeignKey("users.id"), nullable=False)
    recorded_by: Mapped["User"] = relationship("User")


class ActivityLog(Base):
    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    activity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    entity_id: Mapped["int | None"] = mapped_column(Integer, nullable=True)  # type: ignore[valid-type]
    extra_data: Mapped["str | None"] = mapped_column("metadata", Text, nullable=True)

    user: Mapped["User"] = relationship("User")  # type: ignore[arg-type]

    course: Mapped["Course"] = relationship(  # type: ignore[name-defined]
        "Course"
    )


class PrivacyConsent(Base):
    __tablename__ = "privacy_consents"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    consent_given_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(50), default="2026-03-v1", nullable=False)
