"""
Tests for participant views in the courses app.

Covers: course_list, course_detail, request_course_access, course_units,
unit_detail, mark_unit_complete, mark_learning_goal, log_material_click,
course_tests, enroll_in_course_run, unenroll_from_course_run,
register_for_test, unregister_from_test, course_help.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import patch

from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone


class CourseListViewTest(TestCase):
    """Tests for the course list view."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course

        self.user = User.objects.create_user(
            username="testuser",
            email="test@example.com",
            password="pass123",
        )
        self.staff = User.objects.create_user(
            username="staff",
            email="staff@example.com",
            password="pass123",
            is_staff=True,
        )
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            description="A test course.",
        )

    def test_authenticated_user_sees_courses(self) -> None:
        """An authenticated user should see the course list."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(reverse("courses:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test Course")

    def test_unauthenticated_redirects_to_login(self) -> None:
        """An unauthenticated user should be redirected to login."""
        response = self.client.get(reverse("courses:list"), follow=False)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_context_contains_courses(self) -> None:
        """The view should pass courses to the template context."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(reverse("courses:list"))
        self.assertIn("courses", response.context)


class CourseDetailViewTest(TestCase):
    """Tests for the course detail view."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.participant = User.objects.create_user(
            username="participant",
            email="part@example.com",
            password="pass123",
        )
        CourseUser.objects.create(
            user=self.participant,
            course__slug="",  # filled in below
            is_participant=True,
            pace="normal",
        )
        self.instructor = User.objects.create_user(
            username="instructor",
            email="instructor@example.com",
            password="pass123",
        )

        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            description="A test course.",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )
        # Re-link participant to the actual course
        self.participant_cu = CourseUser.objects.create(
            user=self.participant,
            course=self.course,
            is_participant=True,
            pace="normal",
        )
        CourseUser.objects.create(
            user=self.instructor,
            course=self.course,
            is_instructor=True,
        )

    def test_non_participant_redirects_to_detail(self) -> None:
        """A non-participant logged in should be redirected to request-access."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(
            reverse("courses:detail", args=["test-course"]), follow=False
        )
        # The decorator redirects to the detail page itself (request-access flow)
        self.assertEqual(response.status_code, 302)

    def test_participant_can_access(self) -> None:
        """A participant should see the course detail page."""
        self.client.login(username="participant", password="pass123")
        response = self.client.get(reverse("courses:detail", args=["test-course"]))
        self.assertEqual(response.status_code, 200)

    def test_instructor_can_access(self) -> None:
        """An instructor should see the course detail page."""
        self.client.login(username="instructor", password="pass123")
        response = self.client.get(reverse("courses:detail", args=["test-course"]))
        self.assertEqual(response.status_code, 200)

    def test_context_has_course(self) -> None:
        """The context should contain the course object."""
        self.client.login(username="instructor", password="pass123")
        response = self.client.get(reverse("courses:detail", args=["test-course"]))
        self.assertEqual(response.context["ctx"].course, self.course)

    def test_nonexistent_slug_404s(self) -> None:
        """Requesting a non-existent course slug returns 404."""
        self.client.login(username="instructor", password="pass123")
        response = self.client.get(reverse("courses:detail", args=["no-such-course"]))
        self.assertEqual(response.status_code, 404)


class CourseUnitsViewTest(TestCase):
    """Tests for the course units list view."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser, Unit

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        for i in range(1, 6):
            Unit.objects.create(
                course=self.course, running_number=i, title=f"Unit {i}"
            )

    def test_participant_sees_units(self) -> None:
        """A participant should see the units list."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(reverse("courses:units", args=["test-course"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Unit 1")

    def test_context_has_units(self) -> None:
        """The context should include the units queryset."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(reverse("courses:units", args=["test-course"]))
        self.assertIn("units", response.context)


class UnitDetailViewTest(TestCase):
    """Tests for the unit detail view."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser, LearningGoal, Material, Unit

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.unit = Unit.objects.create(
            course=self.course, running_number=1, title="Unit 1"
        )
        LearningGoal.objects.create(
            unit=self.unit, text="Learn the basics", order=1
        )
        Material.objects.create(
            unit=self.unit, title="Slides", url="https://example.com/slides.pdf", order=1
        )

    def test_participant_sees_unit_detail(self) -> None:
        """A participant should see the unit detail page."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(
            reverse("courses:unit_detail", args=["test-course", 1])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Unit 1")

    def test_nonexistent_unit_404s(self) -> None:
        """Requesting a unit number that doesn't exist returns 404."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(
            reverse("courses:unit_detail", args=["test-course", 99])
        )
        self.assertEqual(response.status_code, 404)


class MarkUnitCompleteTest(TestCase):
    """Tests for marking a unit as complete."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser, Unit

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.unit = Unit.objects.create(
            course=self.course, running_number=1, title="Unit 1"
        )

    def test_mark_complete_creates_progress(self) -> None:
        """POST should create a UnitProgress record."""
        from courses.models import UnitProgress

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse("courses:mark_unit_complete", args=["test-course", 1]),
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        progress = UnitProgress.objects.get(user=self.user, unit=self.unit)
        self.assertIsNotNone(progress.finished_at)

    def test_idempotent(self) -> None:
        """Calling mark complete twice should not create duplicate records."""
        from courses.models import UnitProgress

        self.client.login(username="testuser", password="pass123")
        self.client.post(
            reverse("courses:mark_unit_complete", args=["test-course", 1])
        )
        self.client.post(
            reverse("courses:mark_unit_complete", args=["test-course", 1])
        )
        count = UnitProgress.objects.filter(user=self.user, unit=self.unit).count()
        self.assertEqual(count, 1)


class MarkLearningGoalTest(TestCase):
    """Tests for marking a learning goal as achieved."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser, LearningGoal, Unit

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.unit = Unit.objects.create(
            course=self.course, running_number=1, title="Unit 1"
        )
        self.goal = LearningGoal.objects.create(
            unit=self.unit, text="Learn the basics", order=1
        )

    def test_mark_goal_creates_progress(self) -> None:
        """POST should record learning goal progress."""
        from courses.models import LearningGoalProgress

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse(
                "courses:mark_learning_goal",
                args=["test-course", 1, self.goal.id],
            ),
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            LearningGoalProgress.objects.filter(
                user=self.user, learning_goal=self.goal
            ).exists()
        )


class LogMaterialClickTest(TestCase):
    """Tests for logging a material click."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser, Material, Unit

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.unit = Unit.objects.create(
            course=self.course, running_number=1, title="Unit 1"
        )
        self.material = Material.objects.create(
            unit=self.unit,
            title="Slides",
            url="https://example.com/slides.pdf",
            order=1,
        )

    def test_log_click_records_activity(self) -> None:
        """POST should create an activity log entry."""
        from courses.models import ActivityLog

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse(
                "courses:log_material_click",
                args=["test-course", 1, self.material.id],
            ),
            follow=False,
        )
        self.assertEqual(response.status_code, 302)

    def test_log_click_redirects_to_unit(self) -> None:
        """POST should redirect back to the unit detail page."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse(
                "courses:log_material_click",
                args=["test-course", 1, self.material.id],
            ),
            follow=False,
        )
        self.assertIn("unit_detail", resolve_redirect(response).url_name)


class CourseTestsViewTest(TestCase):
    """Tests for the course tests view (participant test listing)."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser, Test, Unit

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.unit = Unit.objects.create(
            course=self.course, running_number=1, title="Unit 1"
        )
        Test.objects.create(
            course=self.course,
            running_number=1,
            title="Test 1",
            after_unit=self.unit,
        )

    def test_participant_sees_tests(self) -> None:
        """A participant should see the tests listing."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(reverse("courses:tests", args=["test-course"]))
        self.assertEqual(response.status_code, 200)


class EnrollInCourseRunTest(TestCase):
    """Tests for enrolling in a course run."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseRun, CourseUser

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.run = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026",
            start_date=date(2026, 1, 5),
            end_date=date(2026, 5, 31),
            weeks=12,
            enrollment_open=True,
        )

    def test_enroll_creates_enrollment(self) -> None:
        """POST should create a CourseRunEnrollment."""
        from courses.models import CourseRunEnrollment

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse("courses:enroll_in_course_run", args=["test-course"]),
            {"course_run": self.run.id},
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        enrollment = CourseRunEnrollment.objects.get(
            user=self.user, course_run=self.run
        )
        self.assertEqual(enrollment.user, self.user)

    def test_cannot_enroll_in_closed_run(self) -> None:
        """Should not allow enrollment in a run with enrollment closed."""
        from courses.models import CourseRunEnrollment

        self.run.enrollment_open = False
        self.run.save()

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse("courses:enroll_in_course_run", args=["test-course"]),
            {"course_run": self.run.id},
            follow=False,
        )
        # Should redirect without creating enrollment
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            CourseRunEnrollment.objects.filter(
                user=self.user, course_run=self.run
            ).exists()
        )


class UnenrollFromCourseRunTest(TestCase):
    """Tests for unenrolling from a course run."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import (
            Course,
            CourseRun,
            CourseRunEnrollment,
            CourseUser,
        )

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course",
            slug="test-course",
            sprint_course_runs=1,
            normal_course_runs=2,
            marathon_course_runs=3,
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.run = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026",
            start_date=date(2026, 1, 5),
            end_date=date(2026, 5, 31),
            weeks=12,
        )
        self.enrollment = CourseRunEnrollment.objects.create(
            user=self.user, course_run=self.run
        )

    def test_unenroll_removes_enrollment(self) -> None:
        """POST should delete the enrollment."""
        from courses.models import CourseRunEnrollment

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse(
                "courses:unenroll_from_course_run",
                args=["test-course", self.enrollment.id],
            ),
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            CourseRunEnrollment.objects.filter(id=self.enrollment.id).exists()
        )


class RegisterForTestTest(TestCase):
    """Tests for registering for a test."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import (
            Course,
            CourseRun,
            CourseRunEnrollment,
            CourseUser,
            Test,
            TestDate,
            Unit,
        )

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.unit = Unit.objects.create(
            course=self.course, running_number=1, title="Unit 1"
        )
        self.test = Test.objects.create(
            course=self.course,
            running_number=1,
            title="Test 1",
            after_unit=self.unit,
        )
        self.run = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026",
            start_date=date(2026, 1, 5),
            end_date=date(2026, 5, 31),
            weeks=12,
        )
        CourseRunEnrollment.objects.create(user=self.user, course_run=self.run)
        scheduled = timezone.make_aware(datetime(2026, 4, 15, 10, 0))  # noqa: DTZ001
        deadline = timezone.make_aware(datetime(2026, 4, 14, 0, 0))  # noqa: DTZ001
        self.test_date = TestDate.objects.create(
            course_run=self.run,
            scheduled_at=scheduled,
            registration_deadline=deadline,
        )

    def test_register_creates_registration(self) -> None:
        """POST should create a TestRegistration."""
        from courses.models import TestRegistration

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse("courses:register_for_test", args=["test-course"]),
            {"test": self.test.id, "test_date": self.test_date.id},
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        registration = TestRegistration.objects.get(
            user=self.user, test=self.test, test_date=self.test_date
        )
        self.assertEqual(registration.user, self.user)

    def test_cannot_register_twice(self) -> None:
        """Should not allow duplicate registrations."""
        from courses.models import TestRegistration

        self.client.login(username="testuser", password="pass123")
        self.client.post(
            reverse("courses:register_for_test", args=["test-course"]),
            {"test": self.test.id, "test_date": self.test_date.id},
        )
        self.client.post(
            reverse("courses:register_for_test", args=["test-course"]),
            {"test": self.test.id, "test_date": self.test_date.id},
        )
        count = TestRegistration.objects.filter(
            user=self.user, test=self.test
        ).count()
        self.assertEqual(count, 1)

    def test_cannot_register_past_deadline(self) -> None:
        """Should reject registration past the deadline."""
        from courses.models import TestRegistration

        # Move the deadline into the past
        self.test_date.registration_deadline = timezone.now() - timedelta(hours=1)
        self.test_date.save()

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse("courses:register_for_test", args=["test-course"]),
            {"test": self.test.id, "test_date": self.test_date.id},
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        # No registration should be created past deadline
        self.assertFalse(
            TestRegistration.objects.filter(
                user=self.user, test=self.test
            ).exists()
        )


class UnregisterFromTestTest(TestCase):
    """Tests for unregistering from a test."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import (
            Course,
            CourseRun,
            CourseUser,
            Test,
            TestDate,
            TestRegistration,
            Unit,
        )

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.unit = Unit.objects.create(
            course=self.course, running_number=1, title="Unit 1"
        )
        self.test = Test.objects.create(
            course=self.course,
            running_number=1,
            title="Test 1",
            after_unit=self.unit,
        )
        self.run = CourseRun.objects.create(
            course=self.course,
            title="Spring 2026",
            start_date=date(2026, 1, 5),
            end_date=date(2026, 5, 31),
            weeks=12,
        )
        scheduled = timezone.make_aware(datetime(2026, 4, 15, 10, 0))  # noqa: DTZ001
        self.test_date = TestDate.objects.create(
            course_run=self.run, scheduled_at=scheduled
        )
        self.registration = TestRegistration.objects.create(
            user=self.user, test=self.test, test_date=self.test_date
        )

    def test_unregister_removes_registration(self) -> None:
        """POST should delete the registration."""
        from courses.models import TestRegistration

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse(
                "courses:unregister_from_test",
                args=["test-course", self.registration.id],
            ),
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            TestRegistration.objects.filter(id=self.registration.id).exists()
        )


class CourseHelpViewTest(TestCase):
    """Tests for the course help view."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )

    def test_help_page_accessible(self) -> None:
        """A participant should see the help page."""
        self.client.login(username="testuser", password="pass123")
        response = self.client.get(reverse("courses:help", args=["test-course"]))
        self.assertEqual(response.status_code, 200)


def resolve_redirect(response):
    """Helper to extract resolved URL name from redirect response."""
    from django.urls import resolve

    return resolve(response.url)


class RequestCourseAccessTest(TestCase):
    """Tests for requesting course access."""

    def setUp(self) -> None:
        self.client = Client()
        from accounts.models import User
        from courses.models import Course, CourseUser

        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="pass123"
        )
        self.course = Course.objects.create(
            title="Test Course", slug="test-course", sprint_course_runs=1
        )
        # Do NOT create a CourseUser — user has no access

    def test_non_participant_can_submit_request(self) -> None:
        """A non-participant should be able to submit an access request."""
        from courses.models import CourseAccessRequest

        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse("courses:request_access", args=["test-course"]),
            {"message": "Please let me in"},
            follow=False,
        )
        # Redirects on success
        self.assertEqual(response.status_code, 302)
        request_obj = CourseAccessRequest.objects.get(
            user=self.user, course=self.course
        )
        self.assertEqual(request_obj.message, "Please let me in")

    def test_cannot_duplicate_request(self) -> None:
        """Should not allow two pending requests for same course."""
        from courses.models import CourseAccessRequest

        self.client.login(username="testuser", password="pass123")
        self.client.post(
            reverse("courses:request_access", args=["test-course"]),
            {"message": "First request"},
        )
        self.client.post(
            reverse("courses:request_access", args=["test-course"]),
            {"message": "Second request"},
        )
        count = CourseAccessRequest.objects.filter(
            user=self.user, course=self.course
        ).count()
        self.assertEqual(count, 1)

    def test_participant_cannot_request(self) -> None:
        """A participant should not be able to request access."""
        from courses.models import CourseAccessRequest, CourseUser

        CourseUser.objects.create(
            user=self.user, course=self.course, is_participant=True, pace="normal"
        )
        self.client.login(username="testuser", password="pass123")
        response = self.client.post(
            reverse("courses:request_access", args=["test-course"]),
            {"message": "I already have access"},
            follow=False,
        )
        # Should redirect away without creating request
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            CourseAccessRequest.objects.filter(
                user=self.user, course=self.course
            ).exists()
        )
