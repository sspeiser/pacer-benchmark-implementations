import datetime
import random
import string
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from courses.models import (
    Course,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    LearningGoalProgress,
    TestDate,
    TestRegistration,
    TestResult,
    UnitProgress,
)

User = get_user_model()


class Command(BaseCommand):
    help = "Creates test data for production testing"

    def handle(self, *args, **options):
        self.stdout.write("Starting test data generation...")

        # 1. Import Course
        yaml_path = "examples/java-programming.yaml"
        if not Path(yaml_path).exists():
            self.stdout.write(self.style.ERROR(f"File not found: {yaml_path}"))
            return

        call_command("import_course", yaml_path, overwrite=True)

        course = Course.objects.get(slug="java-programmierung")
        self.stdout.write(f"Course '{course.title}' ready.")

        # 2. Create Course Runs
        # Run 1: 2025-07-01 to 2025-12-31
        # Run 2: 2026-01-01 to 2026-06-30
        excluded_weeks = [1, 7, 15]

        run1, _ = CourseRun.objects.get_or_create(
            course=course,
            title="Fall 2025",
            defaults={
                "start_date": datetime.date(2025, 7, 1),
                "end_date": datetime.date(2025, 12, 31),
                "weeks": 15,
                "excluded_weeks": excluded_weeks,
                "test_date_count": 6,
                "enrollment_open": False,
            },
        )

        run2, _ = CourseRun.objects.get_or_create(
            course=course,
            title="Spring 2026",
            defaults={
                "start_date": datetime.date(2026, 1, 1),
                "end_date": datetime.date(2026, 6, 30),
                "weeks": 15,
                "excluded_weeks": excluded_weeks,
                "test_date_count": 6,
                "enrollment_open": True,
            },
        )

        # 3. Create Test Dates
        # Weeks: 3, 5, 9, 11, 13, 14
        target_weeks = [3, 5, 9, 11, 13, 14]

        self.create_test_dates(run1, target_weeks)
        self.create_test_dates(run2, target_weeks)

        # 4. Create Users and enrollments
        users_data = []

        enrollment_options = [("both", "both"), ("run2_only", "run2")]
        pace_options = [("normal", "norm"), ("sprint", "spr"), ("marathon", "mara")]
        status_options = [("green", "grn"), ("yellow", "yel"), ("red", "red")]

        for enroll_key, enroll_short in enrollment_options:
            for pace_key, pace_short in pace_options:
                for status_key, status_short in status_options:
                    # Shorter username format
                    username = f"{enroll_short}_{pace_short}_{status_short}"
                    password = self.generate_password()
                    email = f"{username}@example.com"

                    user = self.create_user(username, email, password)
                    users_data.append(f"{username}: {password}")

                    # Course Level Enrollment
                    CourseUser.objects.create(
                        user=user,
                        course=course,
                        is_participant=True,
                        pace=pace_key,
                    )

                    # Run Enrollment
                    runs_to_enroll = [run2]
                    if enroll_key == "both":
                        runs_to_enroll.insert(0, run1)

                    for i, run in enumerate(runs_to_enroll):
                        CourseRunEnrollment.objects.create(
                            user=user, course_run=run, sequence=i + 1
                        )
                        # Simulate progress
                        self.simulate_progress(user, run, pace_key, status_key, course)

        # 5. Output credentials
        output_file = Path("test_users_credentials.txt")
        with open(output_file, "w") as f:
            f.write("\n".join(users_data))

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully created test data. Credentials saved to {output_file}"
            )
        )

    def create_test_dates(self, run, target_weeks):
        run.test_dates.all().delete()

        for week_num in target_weeks:
            days_offset = (week_num - 1) * 7 + 4
            test_date_val = run.start_date + datetime.timedelta(days=days_offset)

            scheduled_at = datetime.datetime.combine(
                test_date_val, datetime.time(14, 0)
            )
            scheduled_at = timezone.make_aware(scheduled_at)
            registration_deadline = scheduled_at - datetime.timedelta(days=1)

            TestDate.objects.create(
                course_run=run,
                scheduled_at=scheduled_at,
                registration_deadline=registration_deadline,
            )

    def create_user(self, username, email, password):
        if User.objects.filter(username=username).exists():
            u = User.objects.get(username=username)
            u.delete()

        user = User.objects.create_user(
            username=username, email=email, password=password
        )
        return user

    def generate_password(self):
        chars = string.ascii_letters + string.digits
        return "".join(random.choice(chars) for _ in range(12))

    def simulate_progress(self, user, run, pace, status, course):
        today = timezone.now()
        is_past_run = run.end_date < today.date()

        # Determine current week
        if is_past_run:
            current_week = 16
        else:
            days_since_start = (today.date() - run.start_date).days
            current_week = (days_since_start // 7) + 1

        total_units = course.units.count()

        if pace == "sprint":
            units_per_week = total_units / 12
        elif pace == "normal":
            units_per_week = total_units / 24
        else:  # marathon
            units_per_week = total_units / 36

        expected_units = int(current_week * units_per_week)

        if status == "green":
            achieved_units = expected_units
        elif status == "yellow":
            achieved_units = max(0, expected_units - 2)
        else:  # red
            achieved_units = max(0, expected_units - 5)

        if is_past_run:
            if status == "green":
                achieved_units = (
                    total_units if pace == "sprint" else int(total_units / 2)
                )
            elif status == "yellow":
                achieved_units = int(total_units * 0.8)
            else:
                achieved_units = int(total_units * 0.2)

        # Process Units
        units = list(course.units.order_by("running_number"))
        for i in range(achieved_units):
            if i >= len(units):
                break
            unit = units[i]

            up, _ = UnitProgress.objects.get_or_create(user=user, unit=unit)
            up.started_at = run.start_date
            up.finished_at = run.start_date
            up.save()

            for goal in unit.learning_goals.all():
                LearningGoalProgress.objects.get_or_create(
                    user=user, learning_goal=goal
                )

        # Process Tests
        tests = course.tests.order_by("running_number")
        # Ensure we only look at past/current test dates
        test_dates = run.test_dates.filter(scheduled_at__lte=today)

        for i, test_date in enumerate(test_dates):
            if i >= len(tests):
                break
            test = tests[i]

            # CRITICAL CHECK: Ensure after_unit is completed
            after_unit = test.after_unit
            is_ready = UnitProgress.objects.filter(
                user=user, unit=after_unit, finished_at__isnull=False
            ).exists()

            if not is_ready:
                # Can't take test if unit not finished
                continue

            should_register = True
            if status == "red" and random.random() < 0.5:
                should_register = False

            if should_register:
                reg, _ = TestRegistration.objects.get_or_create(
                    user=user, test=test, test_date=test_date
                )

                passed = False
                score = Decimal("0.00")
                if status == "green":
                    passed = True
                    score = round(Decimal(str(random.uniform(80, 100))), 2)
                elif status == "yellow":
                    passed = random.random() > 0.3
                    score = (
                        round(Decimal(str(random.uniform(50, 80))), 2) if passed
                        else round(Decimal(str(random.uniform(30, 49))), 2)
                    )
                else:  # red
                    passed = random.random() > 0.8
                    score = (
                        round(Decimal(str(random.uniform(50, 70))), 2) if passed
                        else round(Decimal(str(random.uniform(0, 40))), 2)
                    )

                TestResult.objects.get_or_create(
                    test_registration=reg,
                    defaults={
                        "attended": True,
                        "passed": passed,
                        "score": score,
                        "recorded_by": user,
                    },
                )
