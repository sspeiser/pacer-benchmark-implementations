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

class RenderTest(TestCase):
    def setUp(self):
        User = get_user_model()
        course = Course.objects.create(title="C", slug="c")
        u = Unit.objects.create(course=course, running_number=1, title="u1")
        self.t1 = Test.objects.create(course=course, running_number=1, title="Test One", after_unit=u)
        self.t2 = Test.objects.create(course=course, running_number=2, title="Test Two", after_unit=u)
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
        # alice registered for Test Two (wrong); next unpassed is Test One
        self.reg = TestRegistration.objects.create(user=self.alice, test=self.t2, test_date=self.tdate)
        TestResult.objects.create(test_registration=self.reg, attended=True, score_percentage=55,
                                  passed=False, notes="n", recorded_by=self.instr)

    def test_render(self):
        c = Client(); c.force_login(self.instr)
        url = f"/courses/c/instructor/test-dates/{self.tdate.id}/results/"
        r = c.get(url)
        print("STATUS", r.status_code)
        html = r.content.decode()
        import re
        # print change-related section
        idx = html.find("change-test-entry")
        print("=== CHANGE SECTION ===")
        print(html[idx-200:idx+1200])
        print("=== COUNTS ===")
        print("Change test buttons:", html.count("Change test"))
        print("Add participant:", html.count("Add participant"))
        print("selected opts:", re.findall(r'<option[^>]*selected[^>]*', html))

if __name__ == "__main__":
    unittest.main()
