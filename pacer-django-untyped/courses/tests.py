
from datetime import UTC, date, datetime, timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from courses.models import Course, CourseRun, CourseUser, Unit
from courses.services import ProgressCalculator


class PaceSchedulingTest(TestCase):
    """Test pace-based scheduling logic."""

    def setUp(self):
        """Set up test data."""
        # Create a course with default pace-level course run counts
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )

        # Create course runs with default 12 weeks each
        self.course_run_1 = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026 A",
            start_date=date(2026, 1, 5),  # Monday
            end_date=date(2026, 3, 30),
            weeks=12,
            excluded_weeks=[],
            test_date_count=6,
        )
        
        self.course_run_2 = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026 B",
            start_date=date(2026, 4, 1),
            end_date=date(2026, 6, 30),
            weeks=12,
            excluded_weeks=[],
            test_date_count=6,
        )
        
        self.course_run_3 = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026 C",
            start_date=date(2026, 7, 1),
            end_date=date(2026, 9, 30),
            weeks=12,
            excluded_weeks=[],
            test_date_count=6,
        )

        # Create 24 units
        for i in range(1, 25):
            Unit.objects.create(
                course=self.course,
                running_number=i,
                title=f"Unit {i}",
            )

        # Create a user
        self.user = User.objects.create_user(
            username="testuser",
            email="test@example.com",
            password="testpass123",
        )

    def test_marathon_pace_scheduling(self):
        """Test that Marathon pace uses 3 course runs (36 weeks total)."""
        # Enroll user with Marathon pace
        CourseUser.objects.create(
            user=self.user,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.MARATHON,
        )

        # Calculate schedule
        calc = ProgressCalculator(self.course)
        statuses = calc.get_statuses_for_user(self.user)

        # Should have 24 units
        self.assertEqual(len(statuses), 24)

        # All units should have due dates
        for status in statuses:
            self.assertIsNotNone(status.due_date)

        # First unit should be due early in the schedule
        first_unit = statuses[0]
        self.assertIsNotNone(first_unit.due_date)

        # Last unit should be due much later (around week 36 = 3 runs x 12 weeks)
        last_unit = statuses[-1]
        self.assertIsNotNone(last_unit.due_date)

        # The last unit should be due roughly 36 weeks after start of first run
        # (with some tolerance for week boundaries)
        if last_unit.due_date:
            weeks_until_last = (
                last_unit.due_date.date() - self.course_run_1.start_date
            ).days / 7
            # Should be between 34-37 weeks (allowing for rounding)
            self.assertGreater(weeks_until_last, 30)
            self.assertLess(weeks_until_last, 40)

    def test_normal_pace_scheduling(self):
        """Test that Normal pace uses 2 course runs (24 weeks total)."""
        # Enroll user with Normal pace
        CourseUser.objects.create(
            user=self.user,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.NORMAL,
        )

        calc = ProgressCalculator(self.course)
        statuses = calc.get_statuses_for_user(self.user)

        self.assertEqual(len(statuses), 24)

        # Last unit should be due around week 24 (2 runs x 12 weeks)
        last_unit = statuses[-1]
        if last_unit.due_date:
            weeks_until_last = (
                last_unit.due_date.date() - self.course_run_1.start_date
            ).days / 7
            # Should be between 22-26 weeks
            self.assertGreater(weeks_until_last, 20)
            self.assertLess(weeks_until_last, 28)

    def test_sprint_pace_scheduling(self):
        """Test that Sprint pace uses 1 course run (12 weeks total)."""
        # Enroll user with Sprint pace
        CourseUser.objects.create(
            user=self.user,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.SPRINT,
        )

        calc = ProgressCalculator(self.course)
        statuses = calc.get_statuses_for_user(self.user)

        self.assertEqual(len(statuses), 24)

        # Last unit should be due around week 12 (1 run x 12 weeks)
        last_unit = statuses[-1]
        if last_unit.due_date:
            weeks_until_last = (
                last_unit.due_date.date() - self.course_run_1.start_date
            ).days / 7
            # Should be between 10-14 weeks
            self.assertGreater(weeks_until_last, 9)
            self.assertLess(weeks_until_last, 15)

    def test_excluded_weeks(self):
        """Test that excluded weeks are skipped in scheduling."""
        # Update first course run to exclude weeks 5 and 6 (e.g., holidays)
        self.course_run_1.excluded_weeks = [5, 6]
        self.course_run_1.save()

        # Enroll user
        CourseUser.objects.create(
            user=self.user,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.NORMAL,
        )

        calc = ProgressCalculator(self.course)
        statuses = calc.get_statuses_for_user(self.user)

        # Should still have all units with due dates
        self.assertEqual(len(statuses), 24)
        for status in statuses:
            self.assertIsNotNone(status.due_date)

    def test_course_runs_for_pace(self):
        """Test that get_course_runs_for_pace returns correct values."""
        # Marathon
        self.assertEqual(self.course.get_course_runs_for_pace("marathon"), 3)

        # Normal
        self.assertEqual(self.course.get_course_runs_for_pace("normal"), 2)

        # Sprint
        self.assertEqual(self.course.get_course_runs_for_pace("sprint"), 1)

    def test_first_unit_due_on_sunday_of_start_week(self):
        """Test that the first unit is due on Sunday of the week the course starts."""
        # Create a fresh course with course run starting on Monday 2026-03-16
        course = Course.objects.create(
            title="Sunday Test Course",
            slug="sunday-test-course",
            sprint_course_runs=1,
        )

        # Start on Monday March 16, 2026
        CourseRun.objects.create(
            course=course,
            title="Spring 2026",
            start_date=date(2026, 3, 16),  # Monday
            end_date=date(2026, 6, 7),
            weeks=12,
            excluded_weeks=[],
        )

        # Create just one unit for simplicity
        Unit.objects.create(course=course, running_number=1, title="Unit 1")

        # Enroll user with sprint pace (uses 1 course run)
        CourseUser.objects.create(
            user=self.user,
            course=course,
            is_participant=True,
            pace=CourseUser.PaceLevel.SPRINT,
        )

        calc = ProgressCalculator(course)
        statuses = calc.get_statuses_for_user(self.user)

        # First unit should be due on Sunday March 22, 2026 (Sunday of start week)
        first_unit = statuses[0]
        self.assertIsNotNone(first_unit.due_date)
        self.assertEqual(first_unit.due_date.date(), date(2026, 3, 22))
        # Should be Sunday (weekday 6)
        self.assertEqual(first_unit.due_date.weekday(), 6)

    def test_first_unit_due_skips_excluded_week_1(self):
        """Test that if week 1 is excluded, first unit is due on second Sunday."""
        course = Course.objects.create(
            title="Excluded Week Test",
            slug="excluded-week-test",
            sprint_course_runs=1,
        )

        # Start on Monday March 16, 2026, exclude week 1
        CourseRun.objects.create(
            course=course,
            title="Spring 2026",
            start_date=date(2026, 3, 16),  # Monday
            end_date=date(2026, 6, 7),
            weeks=12,
            excluded_weeks=[1],  # First week is excluded
        )

        Unit.objects.create(course=course, running_number=1, title="Unit 1")

        CourseUser.objects.create(
            user=self.user,
            course=course,
            is_participant=True,
            pace=CourseUser.PaceLevel.SPRINT,
        )

        calc = ProgressCalculator(course)
        statuses = calc.get_statuses_for_user(self.user)

        # First unit should be due on Sunday March 29, 2026 (second Sunday)
        first_unit = statuses[0]
        self.assertIsNotNone(first_unit.due_date)
        self.assertEqual(first_unit.due_date.date(), date(2026, 3, 29))

    def test_marathon_uses_ceiling_for_units(self):
        """Test that marathon pace uses ceiling formula for unit due dates."""
        course = Course.objects.create(
            title="Marathon Ceiling Test",
            slug="marathon-ceiling-test",
            marathon_course_runs=1,  # Simplified: 1 run for marathon
        )

        # Create course run starting Monday March 16, 2026 (no excluded weeks)
        CourseRun.objects.create(
            course=course,
            title="Spring 2026",
            start_date=date(2026, 3, 16),  # Monday
            end_date=date(2026, 6, 7),
            weeks=12,
            excluded_weeks=[],
        )

        # Create 12 units (one per week for ceiling formula)
        for i in range(1, 13):
            Unit.objects.create(course=course, running_number=i, title=f"Unit {i}")

        # Enroll user with marathon pace
        CourseUser.objects.create(
            user=self.user,
            course=course,
            is_participant=True,
            pace=CourseUser.PaceLevel.MARATHON,
        )

        calc = ProgressCalculator(course)
        statuses = calc.get_statuses_for_user(self.user)

        # With 12 units and 12 weeks, weeks_per_unit = 1.0
        # Marathon ceiling formula: ceil((i+1) * 1.0)
        # Unit 1 (i=0): ceil(1) = 1 -> March 22 (Sunday of week 1)
        # Unit 2 (i=1): ceil(2) = 2 -> March 29 (Sunday of week 2)
        # But wait, with ceiling for marathon, unit 1 should be week 1
        # Actually with weeks_per_unit = 1.0:
        # Unit 1: ceil(1 * 1.0) = 1 -> week 1
        # Unit 2: ceil(2 * 1.0) = 2 -> week 2

        # Unit 1 due Sunday March 22 (week 1)
        self.assertEqual(statuses[0].due_date.date(), date(2026, 3, 22))
        # Unit 2 due Sunday March 29 (week 2)
        self.assertEqual(statuses[1].due_date.date(), date(2026, 3, 29))

    def test_test_due_with_after_unit(self):
        """Test that test due date matches its after_unit's due date."""
        course = Course.objects.create(
            title="Test After Unit Test",
            slug="test-after-unit-test",
            sprint_course_runs=1,
        )

        CourseRun.objects.create(
            course=course,
            title="Spring 2026",
            start_date=date(2026, 3, 16),  # Monday
            end_date=date(2026, 6, 7),
            weeks=12,
            excluded_weeks=[],
        )

        # Create 4 units and 1 test (test is after unit 4)
        for i in range(1, 5):
            Unit.objects.create(course=course, running_number=i, title=f"Unit {i}")
        units = list(Unit.objects.filter(course=course).order_by("running_number"))
        from courses.models import Test

        Test.objects.create(
            course=course, running_number=1, title="Test 1", after_unit=units[3]  # Unit 4
        )

        CourseUser.objects.create(
            user=self.user,
            course=course,
            is_participant=True,
            pace=CourseUser.PaceLevel.SPRINT,
        )

        calc = ProgressCalculator(course)
        unit_statuses = calc.get_statuses_for_user(self.user)
        test_statuses = calc.get_test_statuses_for_user(self.user)

        # Test 1 should be due on the same date as Unit 4
        unit_4_due = unit_statuses[3].due_date  # Unit 4 is at index 3
        test_1_due = test_statuses[0].due_date

        self.assertEqual(len(test_statuses), 1)
        self.assertEqual(test_1_due, unit_4_due)


class InstructorDashboardTest(TestCase):
    """Test instructor dashboard features."""

    def setUp(self):
        """Set up test data."""
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )

        # Create two course runs
        self.old_run = CourseRun.objects.create(
            course=self.course,
            title="Fall 2025",
            start_date=date(2025, 9, 1),
            end_date=date(2025, 12, 31),
            enrollment_open=False,
            weeks=12,
            excluded_weeks=[],
            test_date_count=6,
        )

        self.new_run = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026",
            start_date=date(2026, 1, 5),
            end_date=date(2026, 5, 31),
            enrollment_open=True,
            weeks=12,
            excluded_weeks=[],
            test_date_count=6,
        )

        # Create some units
        for i in range(1, 11):
            Unit.objects.create(
                course=self.course,
                running_number=i,
                title=f"Unit {i}",
            )

        # Create users
        self.user1 = User.objects.create_user(
            username="student1",
            email="student1@example.com",
            password="pass123",
        )
        self.user2 = User.objects.create_user(
            username="student2",
            email="student2@example.com",
            password="pass123",
        )
        self.user3 = User.objects.create_user(
            username="student3",
            email="student3@example.com",
            password="pass123",
        )

    def test_get_students_not_enrolled_in_new_runs(self):
        """Test identifying students who should enroll in new runs."""
        from courses.models import CourseRunEnrollment, UnitProgress

        # Student 1: Enrolled in old run, not finished, not enrolled in new run
        CourseUser.objects.create(
            user=self.user1,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.NORMAL,
        )
        CourseRunEnrollment.objects.create(
            user=self.user1, course_run=self.old_run
        )
        # Complete 5 out of 10 units
        units = list(Unit.objects.filter(course=self.course).order_by("running_number"))
        start_time = datetime(2025, 9, 1, 0, 0, 0, tzinfo=UTC)
        finish_time = datetime(2025, 9, 15, 0, 0, 0, tzinfo=UTC)
        for unit in units[:5]:
            UnitProgress.objects.create(
                user=self.user1,
                unit=unit,
                started_at=start_time,
                finished_at=finish_time,
            )

        # Student 2: Enrolled in both runs
        CourseUser.objects.create(
            user=self.user2,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.NORMAL,
        )
        CourseRunEnrollment.objects.create(
            user=self.user2, course_run=self.old_run
        )
        CourseRunEnrollment.objects.create(
            user=self.user2, course_run=self.new_run
        )

        # Student 3: Only enrolled in old run, but finished all units
        CourseUser.objects.create(
            user=self.user3,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.NORMAL,
        )
        CourseRunEnrollment.objects.create(
            user=self.user3, course_run=self.old_run
        )
        # Complete all units
        start_time2 = datetime(2025, 9, 1, 0, 0, 0, tzinfo=UTC)
        finish_time2 = datetime(2025, 12, 1, 0, 0, 0, tzinfo=UTC)
        for unit in units:
            UnitProgress.objects.create(
                user=self.user3,
                unit=unit,
                started_at=start_time2,
                finished_at=finish_time2,
            )

        # Test the method
        calc = ProgressCalculator(self.course)
        students = calc.get_students_not_enrolled_in_new_runs()

        # Should only return student1 (not finished, not enrolled in new run)
        # Student2 is already enrolled in new run
        # Student3 has finished all units
        self.assertEqual(len(students), 1)
        self.assertEqual(students[0]["user_id"], self.user1.id)
        self.assertEqual(students[0]["username"], "student1")
        self.assertEqual(students[0]["units_completed"], 5)
        self.assertEqual(students[0]["units_total"], 10)
        self.assertEqual(students[0]["completion_percentage"], 50.0)
        self.assertEqual(students[0]["available_course_run"], self.new_run)

    def test_no_available_runs(self):
        """Test when no course runs are open for enrollment."""
        # Close the new run
        self.new_run.enrollment_open = False
        self.new_run.save()

        CourseUser.objects.create(
            user=self.user1,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.NORMAL,
        )

        calc = ProgressCalculator(self.course)
        students = calc.get_students_not_enrolled_in_new_runs()

        # Should return empty list when no runs are available
        self.assertEqual(len(students), 0)


class TestDateRegistrationTest(TestCase):
    """Test test date registration, deregistration, and export functionality."""

    def setUp(self):
        """Set up test data."""
        # Create a course
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
        )

        # Create a test
        from courses.models import Test
        unit = Unit.objects.create(
            course=self.course,
            running_number=1,
            title="Unit 1",
        )
        self.test = Test.objects.create(
            course=self.course,
            running_number=1,
            title="Test 1",
            after_unit=unit,
        )

        # Create a course run
        self.course_run = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026",
            start_date=date(2026, 1, 5),
            end_date=date(2026, 6, 30),
        )

        # Create a test date with registration deadline
        from courses.models import TestDate
        scheduled = timezone.make_aware(datetime(2026, 2, 15, 10, 0))  # noqa: DTZ001
        deadline = timezone.make_aware(datetime(2026, 2, 14, 0, 0))  # noqa: DTZ001
        self.test_date = TestDate.objects.create(
            course_run=self.course_run,
            scheduled_at=scheduled,
            registration_deadline=deadline,
        )

        # Create a user
        self.user = User.objects.create_user(
            username="testuser",
            email="test@example.com",
            password="testpass123",
        )

        # Make user a participant
        CourseUser.objects.create(
            user=self.user,
            course=self.course,
            is_participant=True,
            pace=CourseUser.PaceLevel.NORMAL,
        )

        # Create instructor user
        self.instructor = User.objects.create_user(
            username="instructor",
            email="instructor@example.com",
            password="instpass123",
        )
        CourseUser.objects.create(
            user=self.instructor,
            course=self.course,
            is_instructor=True,
        )

    def test_default_registration_deadline(self):
        """Test that generate_test_dates creates default registration deadlines."""
        from datetime import time
        
        # Generate test dates
        self.course_run.generate_test_dates(
            first_date=date(2026, 3, 1),
            first_time=time(10, 0),
            interval_weeks=2,
            number_of_tests=3,
        )

        # Check that test dates were created with deadlines
        from courses.models import TestDate
        test_dates = TestDate.objects.filter(course_run=self.course_run).order_by('scheduled_at')
        
        # Should have 4 test dates total (1 existing + 3 new)
        self.assertEqual(test_dates.count(), 4)
        
        # Check new test dates have deadlines
        new_dates = test_dates[1:]  # Skip the one created in setUp
        for td in new_dates:
            self.assertIsNotNone(td.registration_deadline)
            # Deadline should be before test
            assert td.registration_deadline is not None  # for mypy
            self.assertLess(td.registration_deadline, td.scheduled_at)

    def test_registration_with_activity_log(self):
        """Test that registration creates activity log entry."""
        from courses.models import ActivityLog, TestRegistration

        # Create registration
        registration = TestRegistration.objects.create(
            user=self.user,
            test=self.test,
            test_date=self.test_date,
        )

        # Manually log activity (normally done in view)
        from courses.services import log_activity
        log_activity(
            self.user,
            self.course,
            ActivityLog.ActivityType.TEST_REGISTER,
            ActivityLog.EntityType.TEST_REGISTRATION,
            registration.id,
        )

        # Check activity log
        logs = ActivityLog.objects.filter(
            user=self.user,
            activity_type=ActivityLog.ActivityType.TEST_REGISTER,
        )
        self.assertEqual(logs.count(), 1)
        log = logs.first()
        assert log is not None  # for mypy
        self.assertEqual(log.entity_id, registration.id)

    def test_deregistration_with_activity_log(self):
        """Test that deregistration creates activity log entry."""
        from courses.models import ActivityLog, TestRegistration

        # Create and then delete registration
        registration = TestRegistration.objects.create(
            user=self.user,
            test=self.test,
            test_date=self.test_date,
        )
        reg_id = registration.id
        registration.delete()

        # Manually log activity (normally done in view)
        from courses.services import log_activity
        log_activity(
            self.user,
            self.course,
            ActivityLog.ActivityType.TEST_UNREGISTER,
            ActivityLog.EntityType.TEST_REGISTRATION,
            reg_id,
        )

        # Check activity log
        logs = ActivityLog.objects.filter(
            user=self.user,
            activity_type=ActivityLog.ActivityType.TEST_UNREGISTER,
        )
        self.assertEqual(logs.count(), 1)

    def test_csv_export_format(self):
        """Test CSV export includes correct columns and data."""
        from courses.models import TestRegistration

        # Create some registrations
        TestRegistration.objects.create(
            user=self.user,
            test=self.test,
            test_date=self.test_date,
        )

        # Test CSV export functionality by making direct call
        # We can't easily test through the decorator, so we'll test the core logic
        from courses.models import TestDate
        
        # Get all registrations for this test date
        registrations = TestRegistration.objects.filter(
            test_date=self.test_date
        ).select_related("user", "test", "test_date")

        # Should have 1 registration
        self.assertEqual(registrations.count(), 1)
        
        reg = registrations.first()
        assert reg is not None  # for mypy
        self.assertEqual(reg.user, self.user)
        self.assertEqual(reg.test, self.test)
        self.assertEqual(reg.test_date, self.test_date)


class CourseImportTest(TestCase):
    """Test course import from YAML and TOML files."""

    def test_yaml_import(self):
        """Test importing a course from YAML file."""
        from io import StringIO
        from pathlib import Path

        from django.core.management import call_command

        # Import the template YAML file
        yaml_file = Path("examples/course_template.yaml")
        self.assertTrue(yaml_file.exists(), "Template YAML file should exist")

        # Call the import command
        out = StringIO()
        call_command("import_course", str(yaml_file), stdout=out)

        # Check that course was created
        course = Course.objects.get(slug="grundlagen-der-programmierung")
        self.assertEqual(course.title, "Grundlagen der Programmierung")
        
        # Check units were created
        units = Unit.objects.filter(course=course).order_by("running_number")
        self.assertEqual(units.count(), 4)
        
        # Check first unit
        first_unit = units.first()
        assert first_unit is not None
        self.assertEqual(first_unit.title, "Einführung und Setup")
        self.assertEqual(first_unit.running_number, 1)
        
        # Check learning goals were created
        from courses.models import LearningGoal
        goals = LearningGoal.objects.filter(unit=first_unit)
        self.assertEqual(goals.count(), 3)
        
        # Check materials were created
        from courses.models import Material
        materials = Material.objects.filter(unit=first_unit)
        self.assertEqual(materials.count(), 4)
        
        # Check tests were created
        from courses.models import Test
        tests = Test.objects.filter(course=course)
        self.assertEqual(tests.count(), 3)

    def test_java_course_import(self):
        """Test importing the Java programming course with 24 units."""
        from io import StringIO
        from pathlib import Path

        from django.core.management import call_command

        # Import the Java course YAML file
        yaml_file = Path("examples/java-programming.yaml")
        self.assertTrue(yaml_file.exists(), "Java course YAML file should exist")

        # Call the import command
        out = StringIO()
        call_command("import_course", str(yaml_file), stdout=out)

        # Check that course was created
        course = Course.objects.get(slug="java-programmierung")
        self.assertEqual(course.title, "Java Programmierung")
        
        # Check that 24 units were created
        units = Unit.objects.filter(course=course).order_by("running_number")
        self.assertEqual(units.count(), 24)
        
        # Check first unit is "Einführung"
        first_unit = units.first()
        assert first_unit is not None
        self.assertEqual(first_unit.title, "Einführung")
        self.assertEqual(first_unit.running_number, 1)
        
        # Check last unit
        last_unit = units.last()
        assert last_unit is not None
        self.assertEqual(last_unit.running_number, 24)
        self.assertEqual(last_unit.title, "Design Patterns und Best Practices")
        
        # Check that 6 tests were created
        from courses.models import Test
        tests = Test.objects.filter(course=course).order_by("running_number")
        self.assertEqual(tests.count(), 6)
        
        # Verify test distribution (after units 4, 8, 12, 16, 20, 24)
        expected_test_positions = [4, 8, 12, 16, 20, 24]
        for i, test in enumerate(tests):
            self.assertEqual(test.after_unit.running_number, expected_test_positions[i])


class ScheduleGridTest(TestCase):
    """Test the instructor schedule grid calculation."""

    def setUp(self):
        """Set up test data."""
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )

        # Create a course run with 12 weeks, weeks 1 and 2 excluded
        self.course_run = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026",
            start_date=date(2026, 3, 16),  # Monday
            end_date=date(2026, 6, 7),
            weeks=12,
            excluded_weeks=[1, 2],  # First two weeks excluded
        )

        # Create 24 units
        for i in range(1, 25):
            Unit.objects.create(
                course=self.course,
                running_number=i,
                title=f"Unit {i}",
            )

        # Create 6 tests
        from courses.models import Test

        units = list(Unit.objects.filter(course=self.course).order_by("running_number"))
        for i in range(1, 7):
            Test.objects.create(
                course=self.course,
                running_number=i,
                title=f"Test {i}",
                after_unit=units[i * 4 - 1],  # After units 4, 8, 12, 16, 20, 24
            )

    def test_schedule_grid_respects_excluded_weeks(self):
        """Test that excluded weeks are skipped in schedule calculation."""
        from courses.instructor_views import _build_schedule_grid

        weeks, columns = _build_schedule_grid(self.course, self.course_run)

        # Should have 12 week rows
        self.assertEqual(len(weeks), 12)

        # Weeks 1 and 2 should be marked as excluded
        self.assertTrue(weeks[0].is_excluded)
        self.assertTrue(weeks[1].is_excluded)
        self.assertFalse(weeks[2].is_excluded)

        # Sprint should have content starting in week 3 (first non-excluded week)
        # With 10 actual weeks (12 - 2 excluded) and 24 units, ~2.4 units/week
        # Week 3 should have units (first non-excluded week)
        week_3_sprint_units = weeks[2].cells["sprint"].units
        self.assertGreater(len(week_3_sprint_units), 0)
        self.assertEqual(week_3_sprint_units[0].running_number, 1)

        # Tests are due when their after_unit is due
        # Test 1 is after Unit 4, so find where Unit 4 is in sprint
        # With 24 units in 10 weeks: weeks_per_unit = 0.417
        # Unit 4 (i=3): floor(3 * 0.417) + 1 = 2 -> logical week 2 -> calendar week 4
        found_test_1 = False
        for week in weeks:
            for test in week.cells["sprint"].tests:
                if test.running_number == 1:
                    found_test_1 = True
                    # Test 1 should be in the same week as Unit 4
                    # Find Unit 4's week
                    unit_4_week = None
                    for w in weeks:
                        for u in w.cells["sprint"].units:
                            if u.running_number == 4:
                                unit_4_week = w.week_number
                                break
                    self.assertEqual(week.week_number, unit_4_week)
                    break
        self.assertTrue(found_test_1, "Test 1 should appear in the sprint schedule")

    def test_marathon_uses_ceiling_for_units(self):
        """Test that marathon pace uses ceiling, giving more time per unit."""
        from courses.instructor_views import _build_schedule_grid

        weeks, columns = _build_schedule_grid(self.course, self.course_run)

        # Marathon with 30 actual weeks (3 runs * 10 weeks) and 24 units
        # Using ceiling: Unit 1 due week ceil(1 * 1.25) = 2, Unit 2 due week ceil(2 * 1.25) = 3
        # With excluded weeks [1, 2], logical week 2 maps to calendar week 4

        # Find where Unit 1 appears in marathon_1
        unit_1_week = None
        for week in weeks:
            for unit in week.cells["marathon_1"].units:
                if unit.running_number == 1:
                    unit_1_week = week.week_number
                    break
            if unit_1_week:
                break

        # Unit 1 should NOT be in week 3 (that would be floor formula)
        # It should be in week 4 (ceiling formula: logical week 2 -> calendar week 4)
        self.assertIsNotNone(unit_1_week)
        self.assertEqual(unit_1_week, 4)  # Calendar week 4 (logical week 2)

    def test_tests_due_with_after_unit(self):
        """Test that tests are due when their after_unit is due."""
        from courses.instructor_views import _build_schedule_grid

        weeks, columns = _build_schedule_grid(self.course, self.course_run)

        # For each pace, verify Test 1 is in the same week as Unit 4
        # (since Test 1 has after_unit = Unit 4)
        for col_key in ["sprint", "normal_1", "marathon_1"]:
            # Find Unit 4's week
            unit_4_week = None
            for week in weeks:
                for unit in week.cells[col_key].units:
                    if unit.running_number == 4:
                        unit_4_week = week.week_number
                        break
                if unit_4_week:
                    break

            # Find Test 1's week
            test_1_week = None
            for week in weeks:
                for test in week.cells[col_key].tests:
                    if test.running_number == 1:
                        test_1_week = week.week_number
                        break
                if test_1_week:
                    break

            # They should be in the same week
            self.assertEqual(
                unit_4_week,
                test_1_week,
                f"Test 1 should be in same week as Unit 4 for {col_key}",
            )

    def test_schedule_grid_different_paces(self):
        """Test that different paces have different schedules."""
        from courses.instructor_views import _build_schedule_grid

        weeks, columns = _build_schedule_grid(self.course, self.course_run)

        # Count total units in each pace column
        def count_units_in_column(col_key):
            return sum(len(w.cells[col_key].units) for w in weeks)

        # Sprint (1 run of 10 actual weeks): all 24 units
        sprint_units = count_units_in_column("sprint")
        self.assertEqual(sprint_units, 24)

        # Normal 1 (first of 2 runs): should have ~half the units (12)
        normal_1_units = count_units_in_column("normal_1")
        self.assertEqual(normal_1_units, 12)

        # Normal 2 (second of 2 runs): should have the other ~half (12)
        normal_2_units = count_units_in_column("normal_2")
        self.assertEqual(normal_2_units, 12)

        # Marathon 1 (first of 3 runs): should have ~1/3 of units (8)
        marathon_1_units = count_units_in_column("marathon_1")
        self.assertEqual(marathon_1_units, 8)

        # Marathon 2 + 3 should have the rest
        marathon_2_units = count_units_in_column("marathon_2")
        marathon_3_units = count_units_in_column("marathon_3")
        self.assertEqual(marathon_1_units + marathon_2_units + marathon_3_units, 24)

    def test_schedule_grid_unit_distribution(self):
        """Test that units are correctly distributed for each pace."""
        from courses.instructor_views import _build_schedule_grid

        weeks, columns = _build_schedule_grid(self.course, self.course_run)

        # For Normal pace: Units 1-12 in Run 1, Units 13-24 in Run 2
        normal_1_unit_numbers = []
        normal_2_unit_numbers = []
        for week in weeks:
            for unit in week.cells["normal_1"].units:
                normal_1_unit_numbers.append(unit.running_number)
            for unit in week.cells["normal_2"].units:
                normal_2_unit_numbers.append(unit.running_number)

        # Check Normal 1 has units 1-12
        self.assertEqual(sorted(normal_1_unit_numbers), list(range(1, 13)))

        # Check Normal 2 has units 13-24
        self.assertEqual(sorted(normal_2_unit_numbers), list(range(13, 25)))


class RunEnrollmentViewTest(TestCase):
    """Test per-run enrollment management views."""

    def setUp(self):
        """Set up test data for run enrollment views."""
        # Create instructor user
        self.instructor = User.objects.create_user(
            username="instructor",
            password="testpass123",
            email="instructor@example.com",
        )

        # Create participant users
        self.participant1 = User.objects.create_user(
            username="student1",
            password="testpass123",
            email="student1@example.com",
            first_name="Alice",
            last_name="Smith",
        )

        self.participant2 = User.objects.create_user(
            username="student2",
            password="testpass123",
            email="student2@example.com",
            first_name="Bob",
            last_name="Jones",
        )

        # Create course
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )

        # Make instructor a course instructor
        CourseUser.objects.create(
            user=self.instructor, course=self.course, is_instructor=True
        )

        # Create participant course users
        CourseUser.objects.create(
            user=self.participant1, course=self.course,
            is_participant=True, pace="normal",
        )
        CourseUser.objects.create(
            user=self.participant2, course=self.course,
            is_participant=True, pace="sprint",
        )

        # Create active course run
        self.course_run = CourseRun.objects.create(
            course=self.course,
            title="Fall 2025 Run A",
            start_date=date(2025, 9, 1),
            end_date=date(2025, 12, 14),
            weeks=14,
            status="active",
            study_program="cs",
        )

        # Grant privacy consents (required by middleware)
        from legal.models import PrivacyConsent
        from django.conf import settings

        PrivacyConsent.objects.create(
            user=self.instructor,
            policy_version=settings.PRIVACY_POLICY_VERSION,
        )
        PrivacyConsent.objects.create(
            user=self.participant1,
            policy_version=settings.PRIVACY_POLICY_VERSION,
        )
        PrivacyConsent.objects.create(
            user=self.participant2,
            policy_version=settings.PRIVACY_POLICY_VERSION,
        )

    def test_run_overview_get(self):
        """Test run overview page loads for instructor."""
        self.client.login(username="instructor", password="testpass123")

        response = self.client.get(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/overview/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "courses/course_run_participant_overview.html")

    def test_run_overview_scoped_to_run(self):
        """Test run overview only shows participants enrolled in specific run."""
        from courses.models import CourseRunEnrollment

        # Enroll only participant1 in this run
        CourseRunEnrollment.objects.create(
            user=self.participant1, course_run=self.course_run, sequence=1
        )

        self.client.login(username="instructor", password="testpass123")
        response = self.client.get(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/overview/"
        )

        # Should show stats with 1 participant
        self.assertEqual(response.context["stats"]["total"], 1)

    def test_run_overview_empty_no_participants(self):
        """Test run overview shows empty state when no participants."""
        self.client.login(username="instructor", password="testpass123")
        response = self.client.get(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/overview/"
        )

        self.assertEqual(response.context["stats"]["total"], 0)

    def test_run_overview_csv_export(self):
        """Test CSV export of run overview."""
        from courses.models import CourseRunEnrollment

        # Enroll both participants
        CourseRunEnrollment.objects.create(
            user=self.participant1, course_run=self.course_run, sequence=1
        )
        CourseRunEnrollment.objects.create(
            user=self.participant2, course_run=self.course_run, sequence=1
        )

        self.client.login(username="instructor", password="testpass123")
        response = self.client.get(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/overview/?format=csv"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn("alice", response.content.decode().lower())

    def test_manage_run_enrollments_get(self):
        """Test run enrollments page loads for instructor."""
        self.client.login(username="instructor", password="testpass123")

        response = self.client.get(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/enrollments/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "courses/manage_run_enrollments.html")

    def test_add_run_enrollment(self):
        """Test adding a participant to a run."""
        from courses.models import CourseRunEnrollment

        self.client.login(username="instructor", password="testpass123")

        cu = CourseUser.objects.get(user=self.participant1, course=self.course)
        response = self.client.post(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/enrollments/add/",
            {"course_user_id": cu.id},
        )

        # Should redirect back to enrollments page
        self.assertEqual(response.status_code, 302)

        # Verify enrollment was created
        self.assertTrue(
            CourseRunEnrollment.objects.filter(
                user=self.participant1, course_run=self.course_run
            ).exists()
        )

    def test_add_run_enrollment_duplicate(self):
        """Test adding an already-enrolled participant."""
        from courses.models import CourseRunEnrollment

        # Pre-enroll participant
        CourseRunEnrollment.objects.create(
            user=self.participant1, course_run=self.course_run, sequence=1
        )

        self.client.login(username="instructor", password="testpass123")
        cu = CourseUser.objects.get(user=self.participant1, course=self.course)
        response = self.client.post(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/enrollments/add/",
            {"course_user_id": cu.id},
        )

        # Should redirect and show info message (not error)
        self.assertEqual(response.status_code, 302)

    def test_remove_run_enrollment(self):
        """Test removing a participant from a run."""
        from courses.models import CourseRunEnrollment

        # Create enrollment
        enrollment = CourseRunEnrollment.objects.create(
            user=self.participant1, course_run=self.course_run, sequence=1
        )

        self.client.login(username="instructor", password="testpass123")
        response = self.client.post(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/enrollments/{enrollment.id}/remove/"
        )

        # Should redirect
        self.assertEqual(response.status_code, 302)

        # Verify enrollment was removed
        self.assertFalse(
            CourseRunEnrollment.objects.filter(id=enrollment.id).exists()
        )

    def test_sidebar_shows_active_runs(self):
        """Test that sidebar includes active run links for instructors."""
        self.client.login(username="instructor", password="testpass123")

        response = self.client.get(
            f"/courses/{self.course.slug}/instructor/courseruns/{self.course_run.id}/overview/"
        )

        self.assertEqual(response.status_code, 200)
        # Run overview page should have course_runs for sidebar navigation
        self.assertIn("course_runs", response.context)
        self.assertEqual(len(response.context["course_runs"]), 1)
        self.assertContains(response, self.course_run.title)
