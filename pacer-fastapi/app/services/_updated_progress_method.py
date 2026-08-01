

    def get_run_participant_overview(self, course_run: CourseRun) -> list[ParticipantInfo]:
        """Get participants from this run. Exclude demo runs (R2/R3 multi-run support R6).

        Shows only enrollments made in non-demo status courses for real progress counts."""
        from app.models import CourseUser

        # Join and filter to exclude Demo runs, showing active/completed only for aggregation
        enrollment_query = self.db.query(CourseRunEnrollment) \
            .join(enrollment_query.entity.__class__)  # Type: ignore[attr-defined]
