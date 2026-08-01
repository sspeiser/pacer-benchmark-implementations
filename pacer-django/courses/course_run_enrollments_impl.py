"""Implementation of course_run_enrollments function with permission checks."""

# Function signature and decorator change:
# Original had @with_course_context(require_instructor=True)
# Changed to @with_course_context(require_instructor=False) so page is reachable by all users


def get_implemented_code():
    """Return the new implementation code that should replace original GET path (lines 743-801)."""

    # This replaces POST redirect block through return statement with permission-checked version

    new_get_path = '''        )

    # Only instructors or staff can manage enrollments; non-instructors see roster without controls
    show_controls = ctx.is_instructor or ctx.is_staff

    enrolled_user_ids = list(
        CourseRunEnrollment.objects.filter(course_run=course_run).values_list("user_id", flat=True)
    )

    if show_controls:  # Instructors/staff get full enrollment management interface
        enrolled = (
            CourseUser.objects.filter(course=course, is_participant=True, user_id__in=enrolled_user_ids)
            .select_related("user").order_by("user__username")
        )

        available = (
            CourseUser.objects.filter(
                course=course, is_participant=True).exclude(user_id__in=enrolled_user_ids)
            .select_related("user").order_by("user__username")
        )

        # For move control: collect runs each participant holds so not to suggest as targets
        all_course_runs = CourseRun.objects.filter(course=course).order_by("title")

        enrolled_runs_by_user: dict[int, set[int]] = {}
        for uid, rid in CourseRunEnrollment.objects.filter(
            course_run__course=course
        ).values_list("user_id", "course_run_id"):
            enrolled_runs_by_user.setdefault(uid, set()).add(rid)

        enroll_rows = []
        for cu in enrolled:
            held = enrolled_runs_by_user.get(cu.user_id, set())
            candidate_runs = [run for run in all_course_runs if run.id not in held]
            enroll_rows.append({"course_user": cu, "candidate_runs": candidate_runs})

    else:  # Non-instructors see just roster without any add/remove/move controls or forms
        enrolled = CourseUser.objects.filter(
            course=course, is_participant=True, user_id__in=enrolled_user_ids) \
                .select_related("user").order_by("user__username")

    return render(

# Template will now use these context variables:
# - For instructors (show_controls): enrolled_rows with candidate_runs dict for each participant
#   available list of other participants to add, and move controls rendered in templates
# - For non-instructors: same enrollments roster but without 'available' key so no "Enroll" form shown,
#   and template won't render remove/move forms or any controlling elements
'''

    return new_get_path


if __name__ == "__main__":
    print(get_implemented_code())
