from __future__ import annotations

import datetime

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from legal.models import PrivacyConsent

from .models import (
    Course,
    CourseRun,
    CourseUser,
    Test,
    TestDate,
    TestRegistration,
    TestResult,
    Unit,
)


class CorrectionsSmokeTest(TestCase):
    def setUp(self) -> None:
        self.course = Course.objects.create(slug="c", title="Course")
        u1 = Unit.objects.create(course=self.course, running_number=1, title="U1")
        u2 = Unit.objects.create(course=self.course, running_number=2, title="U2")
        self.t1 = Test.objects.create(
            course=self.course, running_number=1, title="Test One", after_unit=u1
        )
        self.t2 = Test.objects.create(
            course=self.course, running_number=2, title="Test Two", after_unit=u2
        )
        self.course_run = CourseRun.objects.create(
            course=self.course, title="Run", start_date="2025-01-01", end_date="2025-06-01"
        )
        past = timezone.now() - datetime.timedelta(days=10)
        self.test_date = TestDate.objects.create(
            course_run=self.course_run,
            scheduled_at=past,
            registration_deadline=past - datetime.timedelta(days=1),
        )
        self.instructor = User.objects.create_user(
            username="inst", email="inst@example.com", password="x", is_staff=True
        )
        self.p1 = User.objects.create_user(username="alice", email="alice@example.com", password="x")
        self.p2 = User.objects.create_user(username="bob", email="bob@example.com", password="x")
        for p in (self.p1, self.p2):
            CourseUser.objects.create(user=p, course=self.course, is_participant=True)
        PrivacyConsent.objects.create(
            user=self.instructor, policy_version=settings.PRIVACY_POLICY_VERSION
        )

    def url(self, name: str, **kwargs: object) -> str:
        return reverse(name, kwargs={"slug": "c", **kwargs})

    def test_page_renders(self) -> None:
        TestRegistration.objects.create(user=self.p1, test=self.t1, test_date=self.test_date)
        self.client.login(username="inst", password="x")
        resp = self.client.get(self.url("courses:record_test_results", test_date_id=self.test_date.id))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Add participant")
        self.assertContains(resp, "Change test")
        self.assertContains(resp, "Test One")

    def test_add_walk_in_default_test(self) -> None:
        # alice: pass t1 -> next is t2
        reg0 = TestRegistration.objects.create(user=self.p1, test=self.t1, test_date=self.test_date)
        TestResult.objects.create(
            test_registration=reg0, attended=True, percentage=90, passed=True, recorded_by=self.instructor
        )
        self.client.login(username="inst", password="x")
        resp = self.client.post(
            self.url("courses:add_test_registration", test_date_id=self.test_date.id),
            {"participant_id": self.p1.id},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        reg = TestRegistration.objects.get(user=self.p1, test=self.t2, test_date=self.test_date)
        self.assertIsNone(TestResult.objects.filter(test_registration=reg).first())
        self.assertContains(resp, "alice")
        self.assertContains(resp, "Test Two")

    def test_add_walk_in_specific_test_and_duplicate(self) -> None:
        self.client.login(username="inst", password="x")
        self.client.post(
            self.url("courses:add_test_registration", test_date_id=self.test_date.id),
            {"participant_id": self.p2.id, "test_id": self.t1.id},
            follow=True,
        )
        self.assertTrue(TestRegistration.objects.filter(user=self.p2, test=self.t1, test_date=self.test_date).exists())
        resp = self.client.post(
            self.url("courses:add_test_registration", test_date_id=self.test_date.id),
            {"participant_id": self.p2.id, "test_id": self.t1.id},
            follow=True,
        )
        self.assertContains(resp, "already registered")
        self.assertEqual(
            TestRegistration.objects.filter(user=self.p2, test=self.t1, test_date=self.test_date).count(), 1
        )

    def test_change_test_keeps_result(self) -> None:
        reg = TestRegistration.objects.create(user=self.p2, test=self.t2, test_date=self.test_date)
        result = TestResult.objects.create(
            test_registration=reg, attended=True, percentage=40, passed=False,
            notes="was unwell", recorded_by=self.instructor,
        )
        self.client.login(username="inst", password="x")
        resp = self.client.post(
            self.url("courses:change_test_registration_test", test_date_id=self.test_date.id, registration_id=reg.id),
            {"test_id": self.t1.id},
            follow=True,
        )
        reg.refresh_from_db()
        result.refresh_from_db()
        self.assertEqual(reg.test, self.t1)
        self.assertEqual(result.percentage, 40)
        self.assertFalse(result.passed)
        self.assertEqual(result.notes, "was unwell")
        self.assertTrue(result.attended)
        self.assertContains(resp, "Test One")

    def test_change_test_default_is_next_not_passed(self) -> None:
        # bob failed t1 -> t1 is next not-yet-passed
        other_date = TestDate.objects.create(
            course_run=self.course_run, scheduled_at=timezone.now() - datetime.timedelta(days=20),
        )
        reg0 = TestRegistration.objects.create(user=self.p2, test=self.t1, test_date=other_date)
        TestResult.objects.create(
            test_registration=reg0, attended=True, percentage=30, passed=False, recorded_by=self.instructor
        )
        reg = TestRegistration.objects.create(user=self.p2, test=self.t2, test_date=self.test_date)
        self.client.login(username="inst", password="x")
        self.client.post(
            self.url("courses:change_test_registration_test", test_date_id=self.test_date.id, registration_id=reg.id),
            {},
            follow=True,
        )
        reg.refresh_from_db()
        self.assertEqual(reg.test, self.t1)

    def test_no_deadline_block(self) -> None:
        assert self.test_date.registration_deadline is not None
        self.assertLess(self.test_date.registration_deadline, timezone.now())
        self.client.login(username="inst", password="x")
        resp = self.client.post(
            self.url("courses:add_test_registration", test_date_id=self.test_date.id),
            {"participant_id": self.p2.id},
            follow=True,
        )
        self.assertContains(resp, "registered for")
