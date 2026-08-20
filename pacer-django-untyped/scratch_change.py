import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import unittest
from django.test import TestCase, Client
from datetime import datetime, timedelta, timezone
from django.contrib.auth import get_user_model
from django.conf import settings
from courses.models import (Course, Unit, Test, CourseRun, CourseUser,
                           TestDate, TestRegistration, TestResult)
from legal.models import PrivacyConsent

class ChangeTest(TestCase):
    def setUp(self):
        User = get_user_model()
        course = Course.objects.create(title="C", slug="c")
        u = Unit.objects.create(course=course, running_number=1, title="u1")
        self.t1 = Test.objects.create(course=course, running_number=1, title="Test One", after_unit=u)
        self.t2 = Test.objects.create(course=course, running_number=2, title="Test Two", after_unit=u)
        self.t3 = Test.objects.create(course=course, running_number=3, title="Test Three", after_unit=u)
        self.instr = User.objects.create_user("instr", "i@x", "pw")
        CourseUser.objects.create(user=self.instr, course=course, is_instructor=True)
        PrivacyConsent.objects.create(user=self.instr, policy_version=settings.PRIVACY_POLICY_VERSION)
        self.alice = User.objects.create_user("alice", "a@x", "pw")
        CourseUser.objects.create(user=self.alice, course=course, is_participant=True)
        run = CourseRun.objects.create(course=course, title="R", instructor=self.instr,
                                       status="active", start_date=datetime(2025,1,1,tzinfo=timezone.utc),
                                       end_date=datetime(2025,3,1,tzinfo=timezone.utc))
        now = datetime.now(timezone.utc)
        self.tdate = TestDate.objects.create(course_run=run, scheduled_at=now,
                                             registration_deadline=now - timedelta(days=1))

    def url(self):
        return f"/courses/c/instructor/test-dates/{self.tdate.id}/results/"

    def test_change_to_next_unpassed(self):
        c = Client(); c.force_login(self.instr)
        reg = TestRegistration.objects.create(user=self.alice, test=self.t2, test_date=self.tdate)
        TestResult.objects.create(test_registration=reg, attended=True, score_percentage=55,
                                  passed=False, notes="n", recorded_by=self.instr)
        # alice failed t2 -> next unpassed = t1. Change via default (t1).
        r = c.post(self.url(), {"action": "change", "change_reg_id": str(reg.id), "new_test": str(self.t1.id)})
        print("change status", r.status_code, "loc", r.headers.get("Location"))
        reg.refresh_from_db()
        res = TestResult.objects.get(test_registration=reg)
        print("reg.test now", reg.test_id, "res", res.score_percentage, res.passed, res.notes)
        follow = c.get(self.url())
        h = follow.content.decode()
        print("grid shows Test One for this row:", "Test One" in h)
        self.assertEqual(reg.test_id, self.t1.id)
        self.assertEqual(res.score_percentage, 55)

    def test_change_default_empty(self):
        c = Client(); c.force_login(self.instr)
        reg = TestRegistration.objects.create(user=self.alice, test=self.t3, test_date=self.tdate)
        # no test specified -> default next unpassed = t1
        r = c.post(self.url(), {"action": "change", "change_reg_id": str(reg.id), "new_test": ""})
        reg.refresh_from_db()
        print("default-empty change status", r.status_code, "reg.test now", reg.test_id)
        self.assertEqual(reg.test_id, self.t1.id)

    def test_change_duplicate_refused(self):
        c = Client(); c.force_login(self.instr)
        r1 = TestRegistration.objects.create(user=self.alice, test=self.t1, test_date=self.tdate)
        r2 = TestRegistration.objects.create(user=self.alice, test=self.t2, test_date=self.tdate)
        # move r2 to t1 where r1 already exists -> refused
        r = c.post(self.url(), {"action": "change", "change_reg_id": str(r2.id), "new_test": str(self.t1.id)})
        after = TestRegistration.objects.filter(user=self.alice, test=self.t1, test_date=self.tdate).count()
        print("dup change status", r.status_code, "t1 count", after)
        r2.refresh_from_db()
        self.assertEqual(after, 1)
        self.assertEqual(r2.test_id, self.t2.id)  # unchanged

if __name__ == "__main__":
    unittest.main()
