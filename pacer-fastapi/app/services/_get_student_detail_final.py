

    def get_student_detail(
        self, user: User
    ) -> dict[str, object]:
"""Gather all data for a student detail page showing read-only summary across their entire course history (non-demo runs only). Demo run figures excluded per spec requirement that progress stays aggregated."""

# Get pace from CourseUser - needed both in stats and status calculations. Staff users are filtered elsewhere so we can safely assume this is always a non-staff participant here, use normal fallback to match _build_participant_info behavior
cu = self.db.query(CourseRunEnrollment).filter(  # Use join pattern for correct filtering
