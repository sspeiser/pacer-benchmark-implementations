from __future__ import annotations

from datetime import date, datetime

import re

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
    )

    @property
    def full_name(self) -> str:
        name = f"{self.first_name} {self.last_name}".strip()
        return name if name else self.email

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
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    course_users: Mapped[list["CourseUser"]] = relationship("CourseUser", back_populates="course")
    units: Mapped[list["Unit"]] = relationship("Unit", back_populates="course", order_by="Unit.running_number")
    tests: Mapped[list[Test]] = relationship("Test", back_populates="course", order_by="Test.running_number")
    course_runs: Mapped[list[CourseRun]] = relationship(
        "CourseRun", back_populates="course", order_by=CourseRun.start_date  # Changed from start_date sort to allow new columns in list views
    )
    access_requests: Mapped[list["CourseAccessRequest"]] = relationship("CourseAccessRequest", back_populates="course")

    def __repr__(self) -> str:
        return f"<Course {self.slug}>"


class CourseUser(Base):
    __tablename__ = "course_users"
    __table_args__ = (UniqueConstraint("user_id", "course_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    is_participant: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_instructor: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pace: Mapped[str] = mapped_column(String(20), default="normal", nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="course_users")
    course: Mapped["Course"] = relationship("Course", back_populates="course_users")

    def __repr__(self) -> str:
        return f"<CourseUser user={self.user_id} course={self.course_id}>"


class CourseAccessRequest(Base):
    __tablename__ = "course_access_requests"
    __table_args__ = (UniqueConstraint("user_id", "course_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    user: Mapped["User"] = relationship("User")
    course: Mapped["Course"] = relationship("Course", back_populates="access_requests")


class Unit(Base):
    __tablename__ = "units"
    __table_args__ = (UniqueConstraint("course_id", "running_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    running_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    course: Mapped["Course"] = relationship("Course", back_populates="units")
    learning_goals: Mapped[list["LearningGoal"]] = relationship(
        "LearningGoal", back_populates="unit", order_by="LearningGoal.display_order"
    )
    materials: Mapped[list["Material"]] = relationship(
        "Material", back_populates="unit", order_by="Material.display_order"
    )

    def __repr__(self) -> str:
        return f"<Unit {self.running_number}: {self.title}>"


class LearningGoal(Base):
    __tablename__ = "learning_goals"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    unit: Mapped["Unit"] = relationship("Unit", back_populates="learning_goals")
    progress_records: Mapped[list["LearningGoalProgress"]] = relationship(
        "LearningGoalProgress", back_populates="learning_goal"
    )


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    link: Mapped[str] = mapped_column(String(2048), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(20), default="REQUIRED", nullable=False)  # REQUIRED or OPTIONAL
    material_type: Mapped[
        str
    ] = mapped_column(String(20), default="OTHER", nullable=False)  # VIDEO,BOOK,TEXT,ARTICLE,EXERCISE,QUIZ,WORKBOOK,OTHER
    skill_level: Mapped[str] = mapped_column(String(20), default="BASIC", nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    unit: Mapped["Unit"] = relationship("Unit", back_populates="materials")


class Test(Base):
    __tablename__ = "tests"
    __table_args__ = (UniqueConstraint("course_id", "running_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    running_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    after_unit_id: Mapped[
        int | None
    ] = mapped_column(ForeignKey("units.id", ondelete="RESTRICT"), nullable=True)

    course: Mapped["Course"] = relationship("Course", back_populates="tests")
    after_unit: Mapped["Unit | None", lazy="joined"] = relationship(
        "Unit", foreign_keys=[after_unit_id]
    )
    test_dates: Mapped[list[TestDate]] = relationship(
        "TestDate", back_populates="test", cascade="all, delete-orphan"
    )
    registrations: Mapped[list["TestRegistration"]] = relationship("TestRegistration", back_populates="test")

    def __repr__(self) -> str:
        return f"<Test {self.running_number}: {self.title}>"


class CourseRun(Base):
    __tablename__ = "course_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")  # Now can be empty for demo/needs review
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # Optional in old schema
    end_date: Mapped[ date | None ] = mapped_column(Date, nullable=True)  # Changed to optional
    weeks: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    excluded_weeks: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    test_date_count: Mapped[int] = mapped_column( Integer, default=6, nullable=True )  # Changed to optional  
    enrollment_open: Mapped[ bool ] = mapped_column( Boolean , default=True , nullable=True )  # Optional
    
    semester: Mapped[str | None] = mapped_column(String(20), default=None)
    study_program: Mapped[str | None] = mapped_column(String(3), default=None)  
    course_level: Mapped[str | None] = mapped_column(String(6), default=None)  
    instructor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    
    # Status with explicit enum values matching spec (lowercase in DB, uppercase displayed as badges): Active/Completed/Demo 
    status: Mapped[str] = mapped_column(String(15), default="active", nullable=False)

    course: Mapped["Course"] = relationship("Course", back_populates="course_runs")
    
    # Enrollments and test dates kept but optional for runs during migration transition  
    enrollments: Mapped[ list ["CoursesRunEnrollment"] ] = relationship(  \n        "CourseRunEnrollment", back_populates="course_run", cascade ="all, delete-orphan" ) 
    test_dates: Mapped[list[TestDate]] = relationship("TestDate", back_populates="course_run", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<CourseRun {self.title}>"


class CourseRunEnrollment(Base):
    __tablename__ = "course_run_enrollments"
    __table_args__: Mapped[tuple[UniqueConstraint]] = (UniqueConstraint("user_id", "course_run_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    course_run_id: Mapped[int] = mapped_column( ForeignKey ("courses_runs.id") ,nullable=False ) 
    sequence: Mapped[ int ] = mapped_column(Integer, default=1 , nullable=False )  
    enrolled_at: Mapped [ datetime | None] = mapped_column ( DateTime ,default=datetime.utcnow,onupdate=datetime.now()(),ondelete="CASCADE", onnull=True)  # Changed to allow deletion
  

    
class TestDate(Base):
