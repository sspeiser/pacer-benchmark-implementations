#!/usr/bin/env python3
"""Debug script to examine test registration/result data."""
import sys
sys.path.insert(0, '.')

from app.database import engine, SessionLocal
from app.models import *

with SessionLocal() as db:
    course = db.query(Course).first()
    print(f"Course: {course.title} (id={course.id})")

    for test in course.tests:
        print(f"  Test #{test.running_number}: {test.title} (id={test.id})")

    users = db.query(User).filter(User.is_staff == False).all()
    for user in users:
        print(f"\nUser: {user.full_name} ({user.email}, id={user.id})")

        regs = db.query(TestRegistration)\
            .filter(TestRegistration.user_id == user.id)\
            .join(TestRegistration.test)\
            .filter(Test.course_id == course.id)\
            .all()

        for reg in regs:
            run_status = reg.test_date.course_run.status
            result = reg.result
            attended = result.attended if result else None
            passed = result.passed if result else None
            print(f"  Test {reg.test.running_number} | Run: {run_status} | Attended: {attended} | Passed: {passed}")
