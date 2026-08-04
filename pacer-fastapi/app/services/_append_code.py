#!/usr/bin/env python3

NEW_CODE = '''


    def _get_student_course_runs(self, user_id: int) -> list[dict]:  # type: ignore[misc]
        """Return course run data for a student enrolled in the course."""

        from app.models import CourseUser

        cu = (self.db.query(CourseUser).filter(
            CourseUser.user_id == user_id,
            CourseUser.course_id == self.course.id,
        ).first())

        pace: str | None = cu.pace if cu else "normal"

        num_required_map: dict[str, int] = {
            "sprint": self.course.sprint_course_runs,
            "normal": self.course.normal_course_runs,
            "marathon": self.course.marathon_course_runs,
        }

        limit_run_count = num_required_map.get(pace or "normal", 2)

        runs_query = (self.db.query(CourseRunEnrollment).join(
            CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
        ).order_by(CourseRun.start_date.desc())

        enrollments = runs_query.all()  # type: ignore[misc]

        result = []

        for enrollment in sorted(enrollments):
            run_data = {
                "title": str(enrollment.course_run.title),
                "semester": "" if not getattr(enrollment.course_run, 'semester') else
                    str(enrollment.course_run.semester or ""),
                "study_program": "",
                "course_level": "",
                "status": enrollment.course_run.status,
                "start_date_str": enrollment.course_run.start_date.strftime("%d.%m.%Y"),
                "end_date_str": enrollment.course_run.end_date.strftime("%d.%m.%Y"),
            }

        return result


    def get_student_detail_data(self, user_id: int):  # type: ignore[misc]
