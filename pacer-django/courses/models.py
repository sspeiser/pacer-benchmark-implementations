"""
Course models for the Pacer application.

This module defines the core domain models:
- Course, Unit, LearningGoal, Material - Content structure
- CourseUser, CourseAccessRequest - User enrollment and access
- CourseRun, TestDate, Test - Scheduling
- UnitProgress, LearningGoalProgress - Progress tracking
- TestRegistration, TestResult - Test management
- ActivityLog - Activity tracking
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

if TYPE_CHECKING:
    from accounts.models import User


class Course(models.Model):
    """
    Main course entity.

    A course contains units, tests, and can have multiple runs (semesters).
    Users can enroll as participants or be assigned as instructors.
    """

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    slug = models.SlugField(unique=True, max_length=255)

    # Pace-level configuration: how many course runs each pace needs
    sprint_course_runs = models.IntegerField(
        default=1,
        help_text="Number of course runs for sprint pace (default: 1)",
    )
    normal_course_runs = models.IntegerField(
        default=2,
        help_text="Number of course runs for normal pace (default: 2)",
    )
    marathon_course_runs = models.IntegerField(
        default=3,
        help_text="Number of course runs for marathon pace (default: 3)",
    )

    # Many-to-many relationship through CourseUser (handles all roles)
    users: models.ManyToManyField[Any, Any] = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="CourseUser", related_name="courses"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "courses"
        ordering = ["title"]
        indexes = [
            models.Index(fields=["slug"]),
        ]
        permissions = [
            ("can_create_course", "Can create new courses"),
        ]

    def __str__(self) -> str:
        return self.title

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.slug:
            self.slug = slugify(self.title)
        super().save(*args, **kwargs)

    def get_course_runs_for_pace(self, pace: str) -> int:
        """
        Get the number of course runs required for a given pace level.

        Args:
            pace: Pace level ('sprint', 'normal', or 'marathon')

        Returns:
            Number of course runs required for this pace
        """
        pace_map = {
            "sprint": self.sprint_course_runs,
            "normal": self.normal_course_runs,
            "marathon": self.marathon_course_runs,
        }
        return pace_map.get(pace, self.normal_course_runs)


class CourseUser(models.Model):
    """
    User-Course relationship with role flags.

    Single table for all course-level roles. More flexible than separate
    tables for each role type. Easy to add new roles in the future.

    A user can have multiple roles in the same course:
    - Participant: Enrolled student (has pace level)
    - Instructor: Can manage course content and see all participants
    - (Future: TA, Moderator, etc.)
    """

    class PaceLevel(models.TextChoices):
        MARATHON = "marathon", "Marathon"
        NORMAL = "normal", "Normal"
        SPRINT = "sprint", "Sprint"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="course_users"
    )
    course = models.ForeignKey(
        "Course", on_delete=models.CASCADE, related_name="course_users"
    )

    # Role flags - user can have multiple roles
    is_participant = models.BooleanField(
        default=False, help_text="Enrolled as a participant/student"
    )
    is_instructor = models.BooleanField(
        default=False, help_text="Can manage course content and participants"
    )

    # Participant-specific fields (only used if is_participant=True)
    pace = models.CharField(
        max_length=20,
        choices=PaceLevel.choices,
        default=PaceLevel.NORMAL,
        blank=True,
        help_text="Pace level for participants",
    )

    # Metadata
    granted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "course_users"
        unique_together = ("user", "course")
        ordering = ["-granted_at"]
        indexes = [
            models.Index(fields=["user", "course"]),
            models.Index(fields=["course", "is_participant"]),
            models.Index(fields=["course", "is_instructor"]),
        ]

    def __str__(self) -> str:
        roles: list[str] = []
        if self.is_participant:
            roles.append(f"participant ({self.pace})")
        if self.is_instructor:
            roles.append("instructor")
        role_str = ", ".join(roles) if roles else "no role"
        return f"{self.user.username} in {self.course.title} ({role_str})"


class CourseAccessRequest(models.Model):
    """
    User requests to access a course.

    When a user wants to enroll in a course, they submit a request
    that an instructor or admin can approve.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="course_access_requests",
    )
    course = models.ForeignKey(
        "Course", on_delete=models.CASCADE, related_name="access_requests"
    )
    requested_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "course_access_requests"
        unique_together = ("user", "course")
        ordering = ["-requested_at"]
        indexes = [
            models.Index(fields=["course", "requested_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} requests access to {self.course.title}"


class Unit(models.Model):
    """
    A learning unit within a course.

    Units contain learning goals and materials. All units must be completed
    by all participants regardless of pace level.
    """

    course = models.ForeignKey(
        "Course", on_delete=models.CASCADE, related_name="units"
    )
    running_number = models.IntegerField(
        help_text="Sequential number of this unit within the course"
    )
    title = models.CharField(max_length=255)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "units"
        unique_together = ("course", "running_number")
        ordering = ["course", "running_number"]
        indexes = [
            models.Index(fields=["course", "running_number"]),
        ]

    def __str__(self) -> str:
        return f"{self.course.title} - Unit {self.running_number}: {self.title}"

    def get_progress_for_user(self, user: User) -> UnitProgress | None:
        """
        Get user's progress on this unit.

        If prefetched with to_attr='user_progress', uses that (no query).
        Otherwise falls back to a database query.

        Args:
            user: The user to get progress for

        Returns:
            UnitProgress or None if not started
        """
        # Check for prefetched data first (set by Prefetch with to_attr)
        if hasattr(self, "user_progress"):
            progress_list: list[UnitProgress] = self.user_progress
            return progress_list[0] if progress_list else None
        # Fallback to query
        return self.progress_records.filter(user=user).first()


class LearningGoal(models.Model):
    """
    A learning goal within a unit.

    Learning goals are specific objectives students should achieve.
    """

    unit = models.ForeignKey(
        "Unit", on_delete=models.CASCADE, related_name="learning_goals"
    )
    description = models.TextField()
    display_order = models.IntegerField(
        default=0, help_text="Order in which this goal appears in the unit"
    )

    class Meta:
        db_table = "learning_goals"
        ordering = ["unit", "display_order"]
        indexes = [
            models.Index(fields=["unit", "display_order"]),
        ]

    def __str__(self) -> str:
        return f"{self.unit.title} - {self.description[:50]}"


class Material(models.Model):
    """
    Learning material for a unit.

    Materials are resources like videos, books, articles, exercises, etc.
    They can be required or optional, and tagged with skill level.
    """

    class Category(models.TextChoices):
        REQUIRED = "REQUIRED", "Required"
        OPTIONAL = "OPTIONAL", "Optional"

    class MaterialType(models.TextChoices):
        VIDEO = "VIDEO", "Video"
        BOOK = "BOOK", "Book"
        TEXT = "TEXT", "Text"
        ARTICLE = "ARTICLE", "Article"
        EXERCISE = "EXERCISE", "Exercise"
        QUIZ = "QUIZ", "Quiz"
        WORKBOOK = "WORKBOOK", "Workbook"
        OTHER = "OTHER", "Other"

    class SkillLevel(models.TextChoices):
        BASIC = "BASIC", "Basic"
        INTERMEDIATE = "INTERMEDIATE", "Intermediate"
        EXPERT = "EXPERT", "Expert"

    unit = models.ForeignKey(
        "Unit", on_delete=models.CASCADE, related_name="materials"
    )
    title = models.CharField(max_length=255)
    link = models.URLField(blank=True, help_text="URL to the material")
    category = models.CharField(max_length=20, choices=Category.choices)
    material_type = models.CharField(max_length=20, choices=MaterialType.choices)
    skill_level = models.CharField(max_length=20, choices=SkillLevel.choices)
    display_order = models.IntegerField(
        default=0, help_text="Order in which this material appears in the unit"
    )

    class Meta:
        db_table = "materials"
        ordering = ["unit", "display_order"]
        indexes = [
            models.Index(fields=["unit", "display_order"]),
        ]

    def __str__(self) -> str:
        return f"{self.unit.title} - {self.title}"


class Test(models.Model):
    """
    A test in the course.

    Tests are assessments that students take at specific dates.
    They must be completed after a certain unit.
    """

    course = models.ForeignKey(
        "Course", on_delete=models.CASCADE, related_name="tests"
    )
    running_number = models.IntegerField(
        help_text="Sequential number of this test within the course"
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    after_unit = models.ForeignKey(
        "Unit",
        on_delete=models.PROTECT,
        related_name="tests_after",
        help_text="Unit that must be completed before taking this test",
    )

    class Meta:
        db_table = "tests"
        unique_together = ("course", "running_number")
        ordering = ["course", "running_number"]
        indexes = [
            models.Index(fields=["course", "running_number"]),
            models.Index(fields=["after_unit"]),
        ]

    def __str__(self) -> str:
        return f"{self.course.title} - Test {self.running_number}: {self.title}"

    def get_result_for_user(self, user: User) -> TestResult | None:
        """
        Get user's best/latest result for this test.

        If prefetched with to_attr='user_registrations', uses that (no query).
        Otherwise falls back to a database query.

        Args:
            user: The user to get result for

        Returns:
            TestResult or None if no result recorded
        """
        # Check for prefetched data first
        if hasattr(self, "user_registrations"):
            registrations: list[TestRegistration] = self.user_registrations
            for reg in registrations:
                if hasattr(reg, "result"):
                    return reg.result
            return None
        # Fallback to query
        registration = self.registrations.filter(user=user).select_related("result").first()
        if registration is None:
            return None
        return getattr(registration, "result", None)

    def get_registration_for_user(self, user: User) -> TestRegistration | None:
        """
        Get user's registration for this test.

        Args:
            user: The user to get registration for

        Returns:
            TestRegistration or None if not registered
        """
        if hasattr(self, "user_registrations"):
            registrations: list[TestRegistration] = self.user_registrations
            return registrations[0] if registrations else None
        return self.registrations.filter(user=user).first()


class CourseRun(models.Model):
    """
    A specific run (semester/session) of a course.

    Course runs define the actual schedule with weeks, exclusion dates,
    and test dates. Test dates are auto-generated based on scheduling parameters.
    
    Each run carries identity attributes (semester, study program, course level),
    an assigned instructor, and a status to distinguish it from other runs.
    """

    class StudyProgram(models.TextChoices):
        BIF = "BIF", "BIF"
        BWI = "BWI", "BWI"

    class CourseLevel(models.TextChoices):
        PRO_1 = "PRO-1", "PRO-1"
        PRO_2 = "PRO-2", "PRO-2"

    class RunStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        DEMO = "demo", "Demo"

    course = models.ForeignKey(
        "Course", on_delete=models.CASCADE, related_name="course_runs"
    )
    title = models.CharField(max_length=255, help_text='e.g., "Spring 2026", "Fall 2025"')
    start_date = models.DateField()
    end_date = models.DateField()

    # Identity attributes
    semester = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        help_text="Semester identifier (e.g., 2026-WS)",
    )
    study_program = models.CharField(
        max_length=10,
        choices=StudyProgram.choices,
        blank=True,
        null=True,
    )
    course_level = models.CharField(
        max_length=10,
        choices=CourseLevel.choices,
        blank=True,
        null=True,
    )
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_course_runs",
        help_text="Assigned instructor for this run",
    )

    # Status
    status = models.CharField(
        max_length=20,
        choices=RunStatus.choices,
        default=RunStatus.ACTIVE,
    )

    # Scheduling parameters
    weeks = models.IntegerField(
        default=12,
        help_text="Number of weeks in this course run (default: 12)",
    )
    excluded_weeks = models.JSONField(
        default=list,
        blank=True,
        help_text="List of week numbers to exclude from scheduling (e.g., holidays)",
    )
    test_date_count = models.IntegerField(
        default=6,
        help_text="Number of test dates in this course run (default: 6)",
    )

    # Enrollment settings
    enrollment_open = models.BooleanField(
        default=True, help_text="Whether participants can enroll in this run"
    )

    class Meta:
        db_table = "course_runs"
        ordering = ["course", "-start_date"]
        indexes = [
            models.Index(fields=["course", "start_date"]),
        ]

    def __str__(self) -> str:
        return f"{self.course.title} - {self.title}"

    @property
    def needs_review(self) -> bool:
        """Check if the run is missing any identity attributes."""
        return not all([
            self.instructor,
            self.study_program,
            self.course_level,
        ])

    @property
    def sort_key(self) -> tuple:
        """
        Generate a sort key for ordering: semester descending, then study_program ascending,
        then course_level ascending. Runs with no semester sort last.
        """
        # Invert semester for descending order (use empty string which sorts before ")
        semester_key = self.semester or ""
        # For descending, we negate by inverting the string comparison
        # Using a tuple: (has_semester, inverted_semester, study_program, course_level)
        # has_semester=0 for runs WITH semester (sort first), 1 for without
        # To sort descending within those with semesters, invert each char
        if semester_key:
            # Invert semester for descending (reversed string comparison)
            inverted = "".join(chr(0x10FFFF - ord(c)) if c else c for c in semester_key)
            return (0, inverted, self.study_program or "", self.course_level or "")
        return (1, "", self.study_program or "", self.course_level or "")

    def generate_test_dates(
        self,
        *,
        first_date: date,
        first_time: time,
        interval_weeks: int,
        number_of_tests: int,
        skip_dates: set[date] | None = None,
        remove_existing: bool = False,
    ) -> None:
        """
        Generate test dates based on scheduling parameters.

        Args:
            first_date: Date of the first test
            first_time: Time of day for tests
            interval_weeks: Weeks between tests
            number_of_tests: Total number of test dates to generate
            skip_dates: Dates to skip when scheduling
            remove_existing: Whether to remove existing test dates without registrations
        """
        if skip_dates is None:
            skip_dates = set()

        if remove_existing:
            self.test_dates.filter(registrations__isnull=True).delete()

        week_delta = timedelta(weeks=1)
        current_date = first_date
        test_time = first_time

        test_datetimes: list[datetime] = []

        while len(test_datetimes) < number_of_tests:
            while current_date in skip_dates:
                current_date += week_delta

            test_datetimes.append(datetime.combine(current_date, test_time))

            weeks_progressed = 0
            while weeks_progressed < interval_weeks:
                current_date += week_delta
                while current_date in skip_dates:
                    current_date += week_delta
                weeks_progressed += 1

            if current_date > self.end_date + timedelta(days=365):
                break

        test_datetimes = [
            timezone.make_aware(dt) if timezone.is_naive(dt) else dt
            for dt in test_datetimes
        ]

        # Create test dates with default registration deadlines (0 am day before test)
        test_date_objects = []
        for scheduled_dt in test_datetimes:
            # Calculate default registration deadline: 0 am on the day before the test
            deadline_date = scheduled_dt.date() - timedelta(days=1)
            deadline_dt = datetime.combine(deadline_date, time.min)
            if timezone.is_naive(deadline_dt):
                deadline_dt = timezone.make_aware(deadline_dt)

            test_date_objects.append(
                TestDate(
                    course_run=self,
                    scheduled_at=scheduled_dt,
                    registration_deadline=deadline_dt,
                )
            )

        TestDate.objects.bulk_create(test_date_objects)


class CourseRunEnrollment(models.Model):
    """
    Tracks a participant's enrollment in a specific course run.

    Separate from CourseUser which tracks course-level access.
    A participant must have CourseUser.is_participant=True to enroll in runs.
    The sequence field tracks the order of course runs for multi-run paces.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="course_run_enrollments",
    )
    course_run = models.ForeignKey(
        "CourseRun", on_delete=models.CASCADE, related_name="enrollments"
    )
    sequence = models.IntegerField(
        default=1,
        help_text="Order of this course run for the participant (1, 2, 3, etc.)",
    )
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "course_run_enrollments"
        unique_together = ("user", "course_run")
        ordering = ["-enrolled_at"]
        indexes = [
            models.Index(fields=["user", "course_run"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} enrolled in {self.course_run.title}"


class TestDate(models.Model):
    """
    A specific date when a test is offered.

    Multiple tests can be offered at the same test date event.
    """

    course_run = models.ForeignKey(
        "CourseRun", on_delete=models.CASCADE, related_name="test_dates"
    )
    scheduled_at = models.DateTimeField()
    registration_deadline = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Deadline for registration (default: 0 am day before test). Deregistration is allowed until the test starts.",
    )

    class Meta:
        db_table = "test_dates"
        ordering = ["course_run", "scheduled_at"]
        indexes = [
            models.Index(fields=["course_run", "scheduled_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.course_run.title} - Test on {self.scheduled_at.strftime('%Y-%m-%d %H:%M')}"


class UnitProgress(models.Model):
    """
    Tracks a user's progress on a unit.

    Records when a user started and finished a unit.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="unit_progress",
    )
    unit = models.ForeignKey(
        "Unit", on_delete=models.CASCADE, related_name="progress_records"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "unit_progress"
        unique_together = ("user", "unit")
        ordering = ["user", "unit"]
        indexes = [
            models.Index(fields=["user", "unit"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} - {self.unit.title}"

    @property
    def is_started(self) -> bool:
        """Check if the unit has been started."""
        return self.started_at is not None

    @property
    def is_finished(self) -> bool:
        """Check if the unit has been finished."""
        return self.finished_at is not None


class LearningGoalProgress(models.Model):
    """
    Tracks when a user achieves a learning goal.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="learning_goal_achievements",
    )
    learning_goal = models.ForeignKey(
        "LearningGoal", on_delete=models.CASCADE, related_name="achievements"
    )
    achieved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "learning_goal_progress"
        unique_together = ("user", "learning_goal")
        ordering = ["user", "learning_goal"]
        indexes = [
            models.Index(fields=["user", "learning_goal"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} achieved {self.learning_goal.description[:50]}"


class TestRegistration(models.Model):
    """
    A user's registration for a test at a specific date.

    Separated from test results to allow registration without taking the test.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="test_registrations",
    )
    test = models.ForeignKey(
        "Test", on_delete=models.CASCADE, related_name="registrations"
    )
    test_date = models.ForeignKey(
        "TestDate", on_delete=models.CASCADE, related_name="registrations"
    )
    registered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "test_registrations"
        unique_together = ("user", "test", "test_date")
        ordering = ["-registered_at"]
        indexes = [
            models.Index(fields=["user", "test"]),
            models.Index(fields=["test_date"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} registered for {self.test.title}"


class TestResult(models.Model):
    """
    Results of a test taken by a user.

    Links to the registration and tracks attendance, percentage score (0-100), pass/fail.
    The percentage is stored as a float allowing fractional values.
    """

    test_registration = models.OneToOneField(
        "TestRegistration", on_delete=models.CASCADE, related_name="result"
    )
    attended = models.BooleanField(default=False)
    percentage = models.FloatField(null=True, blank=True)
    passed = models.BooleanField(null=True, blank=True)
    notes = models.TextField(blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_test_results",
    )

    class Meta:
        db_table = "test_results"
        ordering = ["-recorded_at"]
        indexes = [
            models.Index(fields=["test_registration"]),
        ]

    def __str__(self) -> str:
        status = "Passed" if self.passed else "Failed"
        return f"{self.test_registration.user.username} - {self.test_registration.test.title}: {status}"


class ActivityLog(models.Model):
    """
    Tracks user activity in courses.

    Logs actions like viewing units, clicking materials, completing goals, etc.
    """

    class ActivityType(models.TextChoices):
        UNIT_VIEW = "UNIT_VIEW", "Unit View"
        MATERIAL_CLICK = "MATERIAL_CLICK", "Material Click"
        UNIT_START = "UNIT_START", "Unit Start"
        UNIT_FINISH = "UNIT_FINISH", "Unit Finish"
        LEARNING_GOAL_COMPLETE = "LEARNING_GOAL_COMPLETE", "Learning Goal Complete"
        TEST_REGISTER = "TEST_REGISTER", "Test Registration"
        TEST_UNREGISTER = "TEST_UNREGISTER", "Test Unregistration"

    class EntityType(models.TextChoices):
        UNIT = "UNIT", "Unit"
        MATERIAL = "MATERIAL", "Material"
        LEARNING_GOAL = "LEARNING_GOAL", "Learning Goal"
        TEST_REGISTRATION = "TEST_REGISTRATION", "Test Registration"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="activity_logs",
    )
    course = models.ForeignKey(
        "Course", on_delete=models.CASCADE, related_name="activity_logs"
    )
    activity_type = models.CharField(max_length=30, choices=ActivityType.choices)
    entity_type = models.CharField(max_length=20, choices=EntityType.choices, blank=True)
    entity_id = models.IntegerField(null=True, blank=True)
    metadata = models.JSONField(
        null=True, blank=True, help_text="Additional data in JSON format"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "activity_log"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "course"]),
            models.Index(fields=["entity_type", "entity_id"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} - {self.activity_type} in {self.course.title}"
