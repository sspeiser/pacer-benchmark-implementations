"""
Instructor-specific views for course management.

All views in this file require instructor role, enforced by
@with_course_context(require_instructor=True).

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Always True in this file
- ctx.is_staff, ctx.is_superuser: Global permissions
"""


import csv
import json
import math
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from .decorators import with_course_context
from .forms import CourseRunForm, CreateTestDatesForm
from .models import (
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    Test,
    TestDate,
    TestRegistration,
    TestResult,
    Unit,
)
from .services import ProgressCalculator


@login_required
@with_course_context(require_instructor=True)
def instructor_dashboard(
    request, slug, ctx = None
):
    """
    Instructor dashboard for a course.

    Shows:
    - Pending access requests
    - Course statistics
    - Quick actions
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Get pending access requests
    pending_requests = CourseAccessRequest.objects.filter(course=course).select_related(
        "user"
    )

    # Get course statistics
    stats = {
        "total_participants": CourseUser.objects.filter(
            course=course, is_participant=True
        ).count(),
        "total_instructors": CourseUser.objects.filter(
            course=course, is_instructor=True
        ).count(),
        "pending_requests": pending_requests.count(),
        "total_units": course.units.count(),
    }

    # Get participants grouped by pace
    participants_by_pace = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .values("pace")
        .annotate(count=Count("id"))
    )

    pace_breakdown = {
        item["pace"]: item["count"] for item in participants_by_pace
    }

    calc = ProgressCalculator(course)
    overview = calc.get_participant_overview()
    stats2 = calc.get_summary_stats()

    return render(
        request,
        "courses/instructor_dashboard.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "dashboard",
            "pending_requests": pending_requests,
            "stats": stats,
            "pace_breakdown": pace_breakdown,
            "pace_choices": CourseUser.PaceLevel.choices,
            "overview": overview,
            "stats2": stats2,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def manage_access_requests(
    request, slug, ctx = None
):
    """
    View and manage course access requests.

    Instructors can approve or reject requests here.
    """
    assert ctx is not None

    pending_requests = (
        CourseAccessRequest.objects.filter(course=ctx.course)
        .select_related("user")
        .order_by("-requested_at")
    )

    return render(
        request,
        "courses/manage_access_requests.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_access",
            "pending_requests": pending_requests,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def approve_access_request(
    request, slug, request_id, ctx = None
):
    """
    Approve a course access request and enroll user as participant.

    Creates a CourseUser with participant role and specified pace level.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:instructor_dashboard", slug=slug)

    access_request = get_object_or_404(
        CourseAccessRequest, id=request_id, course=ctx.course
    )

    # Get pace level from form (default to NORMAL)
    pace = request.POST.get("pace", CourseUser.PaceLevel.NORMAL)

    # Validate pace level
    valid_paces = [choice[0] for choice in CourseUser.PaceLevel.choices]
    if pace not in valid_paces:
        messages.error(request, f"Invalid pace level: {pace}")
        return redirect("courses:instructor_dashboard", slug=slug)

    # Create CourseUser enrollment
    CourseUser.objects.create(
        user=access_request.user, course=ctx.course, is_participant=True, pace=pace
    )

    # Delete the access request
    username = access_request.user.username
    access_request.delete()

    messages.success(
        request, f"Approved! {username} is now enrolled as a participant ({pace} pace)."
    )

    return redirect("courses:instructor_dashboard", slug=slug)


@login_required
@with_course_context(require_instructor=True)
def reject_access_request(
    request, slug, request_id, ctx = None
):
    """
    Reject a course access request.

    Deletes the access request without creating enrollment.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:instructor_dashboard", slug=slug)

    access_request = get_object_or_404(
        CourseAccessRequest, id=request_id, course=ctx.course
    )

    username = access_request.user.username
    access_request.delete()

    messages.info(request, f"Rejected access request from {username}.")

    return redirect("courses:instructor_dashboard", slug=slug)


@login_required
@with_course_context(require_instructor=True)
def manage_participants(
    request, slug, ctx = None
):
    """
    View and manage course participants.

    Shows list of all enrolled participants with their pace levels.
    Allows removing participants or changing their pace.
    """
    assert ctx is not None

    participants = (
        CourseUser.objects.filter(course=ctx.course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    return render(
        request,
        "courses/manage_participants.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_participants",
            "participants": participants,
            "pace_choices": CourseUser.PaceLevel.choices,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def remove_participant(
    request, slug, course_user_id, ctx = None
):
    """
    Remove a participant from the course.

    If user is also an instructor, only removes participant role.
    Otherwise, deletes the CourseUser entirely.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:manage_participants", slug=slug)

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=ctx.course, is_participant=True
    )

    username = course_user.user.username

    # If user is only a participant (not also instructor), delete entirely
    if not course_user.is_instructor:
        course_user.delete()
        messages.success(request, f"Removed {username} from the course.")
    else:
        # User is also instructor, just remove participant role
        course_user.is_participant = False
        course_user.pace = ""
        course_user.save()
        messages.success(
            request, f"Removed participant role from {username} (still an instructor)."
        )

    return redirect("courses:manage_participants", slug=slug)


@login_required
@with_course_context(require_instructor=True)
def change_participant_pace(
    request, slug, course_user_id, ctx = None
):
    """
    Change a participant's pace level.

    Validates the new pace and updates the CourseUser record.
    """
    assert ctx is not None

    if request.method != "POST":
        return redirect("courses:manage_participants", slug=slug)

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=ctx.course, is_participant=True
    )

    new_pace = request.POST.get("pace")
    valid_paces = [choice[0] for choice in CourseUser.PaceLevel.choices]

    if new_pace in valid_paces:
        course_user.pace = new_pace
        course_user.save()
        messages.success(
            request, f"Changed {course_user.user.username}'s pace to {new_pace}."
        )
    else:
        messages.error(request, "Invalid pace level.")

    return redirect("courses:manage_participants", slug=slug)


@login_required
@with_course_context(require_instructor=True)
def manage_course_runs(
    request, slug, ctx = None
):
    """
    Course-run list: every run of the course in one sortable table.

    Defaults to showing every run (every status, every instructor). A status
    filter and a scope (my runs / all runs) narrow it.
    """
    assert ctx is not None

    course_runs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(num_test_dates=Count("test_dates", distinct=True))
    )

    # Enrolled counts exclude staff-role users and enrollments made in
    # Demo runs, so neither contributes to any list or number shown here.
    enrolled_rows = CourseRunEnrollment.objects.filter(
        course_run__course=ctx.course, user__is_staff=False
    ).exclude(course_run__status=CourseRun.Status.DEMO).values_list(
        "course_run_id", "user_id"
    )
    enrolled_by_run = {}
    for course_run_id, user_id in enrolled_rows:
        enrolled_by_run.setdefault(course_run_id, set()).add(user_id)

    status_choices = CourseRun.Status.choices
    valid_statuses = {value for value, _ in status_choices}

    status_filter = request.GET.get("status", "all")
    if status_filter in valid_statuses:
        course_runs = course_runs.filter(status=status_filter)
    else:
        status_filter = "all"

    scope = request.GET.get("scope", "all")
    if scope == "mine":
        course_runs = course_runs.filter(instructor_id=ctx.user_id)
    else:
        scope = "all"

    course_runs = course_runs.order_by(
        "-semester", "study_program", "course_level"
    )
    for course_run in course_runs:
        course_run.num_enrolled = len(enrolled_by_run.get(course_run.id, set()))

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": course_runs,
            "status_choices": status_choices,
            "status_filter": status_filter,
            "scope": scope,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_course_run(
    request, slug, ctx = None
):
    """Create a new course run through an in-application form."""
    assert ctx is not None

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=ctx.course)
        if form.is_valid():
            course_run = form.save(commit=False)
            course_run.course = ctx.course
            course_run.save()
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=ctx.course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "heading": "Create course run",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def edit_course_run(
    request, slug, course_run_id, ctx = None
):
    """Edit an existing course run through an in-application form."""
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=course_run, course=ctx.course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(instance=course_run, course=ctx.course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "form": form,
            "course_run": course_run,
            "heading": "Edit course run",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    Overview of a single course run.

    Shows exactly the participants enrolled in this run (not all
    participants of the course), with the same per-participant figures
    as the course-wide participant overview. Supports CSV export
    via ?format=csv.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    calc = ProgressCalculator(ctx.course)
    participants = calc.get_run_overview(course_run)

    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{ctx.course.slug}_course_run_{course_run.id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Course Runs",
            "Username",
            "Email",
            "Pace",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Test failures",
            "Open failures",
            "Days since last attended",
            "Registered ahead",
            "Overdue Units",
            "Overdue Tests",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.course_run_count,
                p.username,
                p.email,
                p.pace,
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.failed_sittings,
                "" if p.open_failures is None else p.open_failures,
                "" if p.days_since_last_attended is None else p.days_since_last_attended,
                "✓" if p.registered_ahead else "",
                p.overdue_units,
                p.overdue_tests,
                p.status.label,
            ])

        return response

    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    next_test_summary = calc.build_next_test_summary(participants)

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
            "active_run_id": course_run.id,
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": next_test_summary,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
        },
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_participant_detail(
    request, slug, course_run_id, user_id, ctx = None
):
    """
    Read-only detail page for one participant of a course run.

    Shows the participant's headline figures (the same as the run
    overview row), their enrolled course runs, their finished and
    in-progress units, and their full test history with recorded
    results. Makes no changes.
    """
    assert ctx is not None
    from django.contrib.auth import get_user_model
    from django.http import Http404

    user_model = get_user_model()

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)
    user = get_object_or_404(user_model, id=user_id)

    calc = ProgressCalculator(ctx.course)
    rows = calc.get_run_overview(course_run)
    row = next((r for r in rows if r.user_id == user.id), None)
    if row is None:
        raise Http404

    runs = (
        CourseRunEnrollment.objects.filter(user=user, course_run__course=ctx.course)
        .select_related("course_run")
        .order_by("course_run__start_date", "sequence")
    )
    run_list = [
        {
            "title": e.course_run.title,
            "start_date": e.course_run.start_date,
            "end_date": e.course_run.end_date,
            "status": e.course_run.status,
            "status_display": e.course_run.get_status_display(),
            "sequence": e.sequence,
        }
        for e in runs
    ]

    statuses = calc.get_statuses_for_user(user)
    finished_units = [
        {
            "number": s.unit_number,
            "title": s.unit_title,
            "finished_at": s.finished_at,
        }
        for s in statuses
        if s.finished_at
    ]
    in_progress_units = [
        {"number": s.unit_number, "title": s.unit_title}
        for s in statuses
        if s.started_at and not s.finished_at
    ]

    sittings = []
    for reg in TestRegistration.objects.filter(
        user=user, test__course=ctx.course
    ).select_related("test", "test_date", "result").order_by(
        "test_date__scheduled_at", "test"
    ):
        sitting = {
            "test": reg.test,
            "test_date": reg.test_date,
            "attended_label": "",
            "score_label": "",
            "outcome_label": "Awaiting",
            "note": "",
        }
        result = getattr(reg, "result", None)
        if result is not None:
            sitting["attended_label"] = "Yes" if result.attended else "No"
            if result.score_percentage is not None:
                sitting["score_label"] = f"{result.score_percentage}%"
            if result.passed and result.attended:
                sitting["outcome_label"] = "Passed"
            elif result.attended and not result.passed:
                sitting["outcome_label"] = "Failed"
            else:
                sitting["outcome_label"] = ""
            if result.notes:
                sitting["note"] = result.notes
        sittings.append(sitting)

    stats = {
        "course_runs": row.course_run_count,
        "units": f"{row.units_completed}/{row.units_due} ({row.units_percentage}%)",
        "tests": f"{row.tests_completed}/{row.tests_due} ({row.tests_percentage}%)",
        "test_failures": row.failed_sittings,
        "open_failures": "" if row.open_failures is None else row.open_failures,
        "days_since_last_attended": (
            "" if row.days_since_last_attended is None else row.days_since_last_attended
        ),
        "registered_ahead": "Yes" if row.registered_ahead else "No",
        "next_test": (
            ""
            if row.next_test_number is None
            else f"Test {row.next_test_number} \u2014 {row.next_test_title}"
        ),
        "pace": row.pace,
        "status": row.status,
    }

    return render(
        request,
        "courses/course_run_participant_detail.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
            "course_run": course_run,
            "user": user,
            "stats": stats,
            "runs": run_list,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "sittings": sittings,
        },
    )


NOT_INSTRUCTOR_MESSAGE = "Only instructors can change enrollments."


@login_required
@with_course_context()
def course_run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    Enrollments page for a course run.

    Visible to any participant of the course. Only instructors see and
    may use the enroll, move and remove controls; everyone else is told
    why on the page itself and any mutation attempt is refused.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, NOT_INSTRUCTOR_MESSAGE)
            return redirect(
                "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
            )

        course_user = get_object_or_404(
            CourseUser,
            id=request.POST.get("course_user_id"),
            course=ctx.course,
            is_participant=True,
        )

        username = course_user.user.username
        already = CourseRunEnrollment.objects.filter(
            user=course_user.user, course_run=course_run
        ).exists()

        if already:
            messages.info(request, f"{username} is already enrolled in {course_run.title}.")
        else:
            CourseRunEnrollment.objects.create(
                user=course_user.user, course_run=course_run
            )
            messages.success(request, f"Enrolled {username} in {course_run.title}.")

        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    enrolled = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = [e.user_id for e in enrolled]

    # Candidate runs for "Move to another run": every other run of the
    # course the participant is not already enrolled in.
    course_runs = list(
        CourseRun.objects.filter(course=ctx.course).order_by("start_date", "id")
    )
    enrolled_run_ids_by_user = {}
    enrollment_rows = CourseRunEnrollment.objects.filter(
        user_id__in=enrolled_user_ids, course_run__course=ctx.course
    ).values_list("user_id", "course_run_id")
    for user_id, course_run_id in enrollment_rows:
        enrolled_run_ids_by_user.setdefault(user_id, set()).add(course_run_id)
    enrollments_with_options = []
    for enrollment in enrolled:
        own_run_ids = enrolled_run_ids_by_user.get(enrollment.user_id, set())
        enrollment.move_options = [
            run for run in course_runs if run.id not in own_run_ids
        ]
        enrollments_with_options.append(enrollment)

    enrollment_options = (
        CourseUser.objects.filter(course=ctx.course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "course_run_enrollments",
            "course_run": course_run,
            "enrolled": enrollments_with_options,
            "enrollment_options": enrollment_options,
        },
    )


@login_required
@with_course_context()
def course_run_remove_enrollment(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """Remove a participant from a course run (instructors only)."""
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if not ctx.is_instructor:
        messages.error(request, NOT_INSTRUCTOR_MESSAGE)
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    enrollment = get_object_or_404(CourseRunEnrollment, id=enrollment_id, course_run=course_run)

    username = enrollment.user.username
    enrollment.delete()

    messages.success(request, f"Removed {username} from {course_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def course_run_move_enrollment(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """Move a participant from one course run to another (instructors only).

    Deletes the enrollment in the current run and creates one in the
    selected run. Recorded test results stay untouched.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if not ctx.is_instructor:
        messages.error(request, NOT_INSTRUCTOR_MESSAGE)
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )

    username = enrollment.user.username
    target_run_id = request.POST.get("target_run_id")
    target_run = None
    if target_run_id:
        target_run = get_object_or_404(
            CourseRun, id=target_run_id, course=ctx.course
        )

    if target_run is None or target_run.id == course_run.id:
        messages.error(request, "Select a course run to move the participant to.")
    elif CourseRunEnrollment.objects.filter(
        user=enrollment.user, course_run=target_run
    ).exists():
        messages.info(
            request, f"{username} is already enrolled in {target_run.title}."
        )
    else:
        CourseRunEnrollment.objects.create(
            user=enrollment.user, course_run=target_run
        )
        enrollment.delete()
        messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context(require_instructor=True)
def course_run_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    A run's test-dates page.

    Lists the run's test dates and offers recording results, exporting
    registrations, and generating new test dates.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)
    test_dates = course_run.test_dates.prefetch_related("registrations").all()

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "test_dates": test_dates,
            "form": CreateTestDatesForm(),
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Generate test dates for a course run.

    Handles form submission to bulk-create test dates with regular intervals.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if request.method == "POST":
        form = CreateTestDatesForm(request.POST)
        if form.is_valid():
            course_run.generate_test_dates(
                first_date=form.cleaned_data["first_date"],
                first_time=form.cleaned_data["first_time"],
                interval_weeks=form.cleaned_data["interval"],
                number_of_tests=form.cleaned_data["number_of_tests"],
                skip_dates=form.get_skip_dates(),
                remove_existing=form.cleaned_data["remove_existing_test_dates"],
            )
            return redirect(
                "courses:course_run_test_dates",
                slug=slug,
                course_run_id=course_run_id,
            )
    else:
        form = CreateTestDatesForm()

    return render(
        request,
        "courses/create_test_dates.html",
        {
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def export_test_date_registrations(
    request, slug, test_date_id, ctx = None
):
    """
    Export CSV of participants registered for a test date.

    CSV includes:
    - Participant data (id, username, email, first_name, last_name)
    - Test date
    - Test number
    - JSON field with user's test history (past dates and tests)
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    # Get all registrations for this test date
    registrations = TestRegistration.objects.filter(
        test_date=test_date
    ).select_related("user", "test", "test_date").order_by("user__username")

    # Get all user IDs to fetch their past registrations
    user_ids = [reg.user_id for reg in registrations]
    
    # Fetch all past registrations for all users in a single query to avoid N+1
    past_registrations_qs = TestRegistration.objects.filter(
        user_id__in=user_ids,
        test__course=course,
        test_date__scheduled_at__lt=test_date.scheduled_at,
    ).select_related("test", "test_date", "result").order_by("user_id", "test_date__scheduled_at")
    
    # Group past registrations by user_id
    past_registrations_by_user = {}
    for past_reg in past_registrations_qs:
        if past_reg.user_id not in past_registrations_by_user:
            past_registrations_by_user[past_reg.user_id] = []
        past_registrations_by_user[past_reg.user_id].append(past_reg)

    # Create CSV response
    response = HttpResponse(content_type="text/csv")
    filename = f"test_date_{test_date.scheduled_at.strftime('%Y%m%d_%H%M')}_registrations.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    writer = csv.writer(response)
    
    # Write header
    writer.writerow([
        "User ID",
        "Username",
        "Email",
        "First Name",
        "Last Name",
        "Test Date",
        "Test Number",
        "Test Title",
        "History (JSON)",
    ])

    # Write data rows
    for reg in registrations:
        user = reg.user
        
        # Get user's test history from prefetched data
        past_registrations = past_registrations_by_user.get(user.id, [])
        
        history = []
        for past_reg in past_registrations:
            history_entry = {
                "date": past_reg.test_date.scheduled_at.isoformat(),
                "test_number": past_reg.test.running_number,
                "test_title": past_reg.test.title,
            }
            if hasattr(past_reg, "result"):
                history_entry["attended"] = past_reg.result.attended
                history_entry["passed"] = past_reg.result.passed
                history_entry["score_percentage"] = past_reg.result.score_percentage
            history.append(history_entry)
        
        history_json = json.dumps(history)
        
        writer.writerow([
            user.id,
            user.username,
            user.email,
            user.first_name,
            user.last_name,
            test_date.scheduled_at.strftime("%Y-%m-%d %H:%M"),
            reg.test.running_number,
            reg.test.title,
            history_json,
        ])

    return response


@login_required
@with_course_context(require_instructor=True)
def participant_overview(
    request, slug, ctx = None
):
    """
    Instructor overview of all participants.

    Shows a table with comprehensive participant data including:
    - Unit and test completion with percentages
    - Failed tests count
    - Earliest course run enrolled
    - Pace level
    - Next unit and test
    - Overall status (green/yellow/red)

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from .services import ProgressCalculator

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview()

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_participant_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Pace",
            "Earliest Course Run",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Tests Failed",
            "Next Unit",
            "Next Test",
            "Overdue Units",
            "Overdue Tests",
            "Status",
        ])

        for p in participants:
            writer.writerow([
                p.display_name,
                p.username,
                p.email,
                p.pace,
                p.earliest_course_run or "",
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.tests_failed,
                f"Unit {p.next_unit_number}" if p.next_unit_number else "",
                f"Test {p.next_test_number}" if p.next_test_number else "",
                p.overdue_units,
                p.overdue_tests,
                p.status.label,
            ])

        return response

    # Get summary stats for the header
    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    return render(
        request,
        "courses/participant_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "participant_overview",
            "participants": participants,
            "stats": {
                "total": total,
                "green": green_count,
                "yellow": yellow_count,
                "red": red_count,
            },
        },
    )


class WeekScheduleCell:
    """A cell in the schedule grid showing what's due for a pace/run combination."""

    def __init__(self, units, tests):
        self.units = units
        self.tests = tests


class WeekRow:
    """A row in the schedule grid representing one calendar week."""

    def __init__(self, week_number, sunday_date, is_excluded, cells):
        self.week_number = week_number
        self.sunday_date = sunday_date
        self.is_excluded = is_excluded
        # Cells keyed by column name (e.g., "normal_1", "sprint", "marathon_2")
        self.cells = cells


def _build_schedule_grid(
    course, course_run
):
    """
    Build a grid showing what's due each week for each pace/run combination.

    The grid shows:
    - Rows: Calendar weeks of the specified course run
    - Columns: Different pace/run combinations
    - Cells: Units and tests due that week for that pace/run

    The schedule is calculated assuming all course runs have the same structure
    (same number of weeks, same excluded weeks) as the specified course run.

    Args:

    Returns:
        Tuple of (list of WeekRow objects, list of column headers)
    """
    template_run = course_run

    # Get units and tests
    units = list(Unit.objects.filter(course=course).order_by("running_number"))
    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    weeks_per_run = template_run.weeks
    excluded_weeks_set = set(template_run.excluded_weeks or [])

    # Build list of non-excluded calendar weeks (1-indexed)
    non_excluded_weeks = [w for w in range(1, weeks_per_run + 1) if w not in excluded_weeks_set]
    actual_weeks_per_run = len(non_excluded_weeks)

    # Calculate Sunday of first week
    start_date = template_run.start_date
    days_until_sunday = (6 - start_date.weekday()) % 7
    first_sunday = start_date + timedelta(days=days_until_sunday)

    # Define pace configurations: (col_key, num_runs_for_pace, run_offset)
    pace_configs = [
        ("sprint", "sprint", 0),
        ("normal_1", "normal", 0),
        ("normal_2", "normal", 1),
        ("marathon_1", "marathon", 0),
        ("marathon_2", "marathon", 1),
        ("marathon_3", "marathon", 2),
    ]

    # Build week rows
    weeks = []
    for week_num in range(1, weeks_per_run + 1):
        sunday_date = first_sunday + timedelta(days=(week_num - 1) * 7)
        is_excluded = week_num in excluded_weeks_set

        cells = {}
        for col_key, pace_name, run_offset in pace_configs:
            cells[col_key] = WeekScheduleCell(units=[], tests=[])

        weeks.append(
            WeekRow(
                week_number=week_num,
                sunday_date=sunday_date,
                is_excluded=is_excluded,
                cells=cells,
            )
        )

    # Calculate for each pace/run combination
    for col_key, pace_name, run_offset in pace_configs:
        num_course_runs = course.get_course_runs_for_pace(pace_name)
        total_actual_weeks = actual_weeks_per_run * num_course_runs

        if total_actual_weeks == 0:
            continue

        # Build mapping: logical_week (1-indexed) -> (run_index, calendar_week)
        # This represents all weeks across all runs for this pace
        week_mapping = []
        for run_idx in range(num_course_runs):
            for calendar_week in non_excluded_weeks:
                week_mapping.append((run_idx, calendar_week))

        # Distribute units across logical weeks
        # Marathon uses ceiling (more time per unit), others use floor
        # Also build a mapping of unit_id -> (run_idx, calendar_week) for test placement
        unit_week_mapping = {}
        total_units = len(units)
        if total_units > 0:
            for i, unit in enumerate(units):
                weeks_per_unit = total_actual_weeks / total_units
                if pace_name == "marathon":
                    # Marathon: use ceiling, unit 1 due week 2, unit 2 due week 3, etc.
                    logical_week = min(math.ceil((i + 1) * weeks_per_unit), total_actual_weeks)
                else:
                    # Sprint/Normal: use floor
                    logical_week = min(math.floor(i * weeks_per_unit) + 1, total_actual_weeks)
                logical_week_idx = logical_week - 1  # Convert to 0-indexed

                if logical_week_idx < len(week_mapping):
                    run_idx, calendar_week = week_mapping[logical_week_idx]
                    unit_week_mapping[unit.id] = (run_idx, calendar_week)

                    # Only show in grid if it's in the specified run
                    if run_idx == run_offset:
                        for row in weeks:
                            if row.week_number == calendar_week:
                                row.cells[col_key].units.append(unit)
                                break

        # Place tests in the same week as their after_unit
        # Tests are due when the required unit content has been covered
        for test in tests:
            after_unit_id = test.after_unit_id
            if after_unit_id in unit_week_mapping:
                run_idx, calendar_week = unit_week_mapping[after_unit_id]

                if run_idx == run_offset:
                    for row in weeks:
                        if row.week_number == calendar_week:
                            row.cells[col_key].tests.append(test)
                            break

    columns = ["Sprint", "Normal 1", "Normal 2", "Marathon 1", "Marathon 2", "Marathon 3"]
    return weeks, columns


@login_required
@with_course_context(require_instructor=True)
def course_run_schedule(
    request,
    slug,
    course_run_id,
    ctx = None,
):
    """
    Display a schedule overview showing what's due each week for each pace level.

    Shows a grid with:
    - Rows: weeks (including excluded weeks marked)
    - Columns: Normal Run 1, Normal Run 2, Sprint, Marathon Run 1/2/3
    - Cells: units and tests due that week
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)
    weeks, columns = _build_schedule_grid(course, course_run)

    return render(
        request,
        "courses/course_run_schedule.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


def _participant_name(user):
    return user.get_full_name() or user.username


def _next_unpassed_test(user, course):
    """
    The course's lowest-numbered test for which the user has no recorded
    passing result, or None if they have passed every test.

    A passing result requires attendance and a recorded pass; a failed,
    missed, ungraded, or merely registered-for test does not count.
    """
    passed_test_ids = TestResult.objects.filter(
        attended=True,
        passed=True,
        test_registration__user=user,
    ).values_list("test_registration__test_id", flat=True)
    return course.tests.exclude(pk__in=passed_test_ids).first()


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request,
    slug,
    test_date_id,
    ctx = None,
):
    """
    Record or edit test results for all registrations on a test date.

    The same page also reconciles the record with what actually happened:
    an instructor can register a participant who showed up but was not
    registered, and change which test an existing registration is for.
    Those corrections never create or touch a score or pass/fail decision,
    and they are not limited by a registration deadline or by the test
    date having passed.

    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    def page_context():
        registrations = (
            TestRegistration.objects.filter(test_date=test_date)
            .select_related("user", "test", "result")
            .order_by("user__last_name", "user__first_name", "user__username")
        )
        for reg in registrations:
            # Default target for the row's "change test" control: the
            # participant's next not-yet-passed test, falling back to the
            # test the registration is already for.
            default_target = _next_unpassed_test(reg.user, course)
            reg.change_test_default = (
                default_target if default_target else reg.test
            )

        # Data-quality signal: a pass-or-fail recorded without attendance
        # is reported as "not taken" (absent) - surface it for review.
        needs_review = []
        for reg in registrations:
            if (
                hasattr(reg, "result")
                and reg.result
                and not reg.result.attended
                and reg.result.passed is not None
            ):
                needs_review.append(_participant_name(reg.user))

        return {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "needs_review": needs_review,
            "all_tests": course.tests.order_by("running_number"),
            "participants": (
                CourseUser.objects.filter(course=course, is_participant=True)
                .select_related("user")
                .order_by("user__username")
            ),
        }

    def render_page():
        return render(
            request,
            "courses/instructor/record_test_results.html",
            page_context(),
        )

    def redirect_page():
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    if request.method == "POST":
        if "add_participant" in request.POST:
            return _handle_add_participant(
                request, course, test_date, render_page, redirect_page
            )
        if "change_test" in request.POST:
            return _handle_change_test(
                request, course, test_date, render_page, redirect_page
            )

        registrations = page_context()["registrations"]

        parsed = []
        errors = []

        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            score_str = request.POST.get(f"{prefix}_score_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            name = reg.user.get_full_name() or reg.user.username
            score = None
            if score_str:
                try:
                    score = float(score_str.replace(",", "."))
                except ValueError:
                    errors.append(
                        f"{name}: '{score_str}' is not a number. "
                        "Enter a percentage between 0 and 100."
                    )
                    continue
                if not 0 <= score <= 100:
                    errors.append(
                        f"{name}: {score_str} is outside the allowed range. "
                        "Enter a percentage between 0 and 100."
                    )
                    continue

            passed = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
                passed = False

            parsed.append((reg, attended, score, passed, notes))

        if errors:
            for error in errors:
                messages.error(request, error)
            return render_page()

        for reg, attended, score, passed, notes in parsed:
            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults={
                    "attended": attended,
                    "score_percentage": score,
                    "passed": passed,
                    "notes": notes,
                    "recorded_by": request.user,
                },
            )

        messages.success(request, "Test results saved successfully.")
        return redirect_page()

    return render_page()


def _handle_add_participant(
    request,
    course,
    test_date,
    render_page,
    redirect_page,
):
    """
    Register a course participant for a chosen test on this page's test
    date (a "walk-in").

    If no specific test is chosen, the participant's next not-yet-passed
    test is used; if they have passed every test, a test must be chosen
    explicitly. A duplicate registration is refused. The new registration
    carries no result - no score, no pass/fail.
    """
    course_user = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .filter(user_id=request.POST.get("add_user_id"))
        .first()
    )
    if course_user is None:
        messages.error(request, "Choose a participant of the course to register.")
        return render_page()

    user = course_user.user

    test = None
    test_id = request.POST.get("add_test_id")
    if test_id:
        test = course.tests.filter(pk=test_id).first()
        if test is None:
            messages.error(request, "Choose a test of the course.")
            return render_page()
    else:
        test = _next_unpassed_test(user, course)
        if test is None:
            messages.error(
                request,
                f"{_participant_name(user)} has passed every test; choose a test "
                "to register them for.",
            )
            return render_page()

    name = _participant_name(user)
    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.error(
            request,
            f"{name} is already registered for {test.title} on this test date; "
            "nothing was changed.",
        )
        return render_page()

    TestRegistration.objects.create(user=user, test=test, test_date=test_date)
    messages.success(
        request, f"{name} registered for {test.title} on this test date."
    )
    return redirect_page()


def _handle_change_test(
    request,
    course,
    test_date,
    render_page,
    redirect_page,
):
    """
    Change which test a registration on this page's test date is for.

    The registration stays on the same test date; only its test changes.
    Any result (attendance, score, pass/fail, notes) stays attached to
    the registration and is otherwise untouched. Moving the registration
    into one that already exists is refused.
    """
    reg = (
        TestRegistration.objects.filter(
            test_date=test_date, pk=request.POST.get("change_test")
        )
        .select_related("user", "test")
        .first()
    )
    if reg is None:
        messages.error(request, "That registration was not found on this test date.")
        return render_page()

    new_test = None
    new_test_id = request.POST.get(f"new_test_{reg.pk}")
    if new_test_id:
        new_test = course.tests.filter(pk=new_test_id).first()
        if new_test is None:
            messages.error(request, "Choose a test of the course.")
            return render_page()
    else:
        new_test = _next_unpassed_test(reg.user, course)
        if new_test is None:
            messages.error(
                request,
                f"Choose the test to move {_participant_name(reg.user)}'s "
                "registration to.",
            )
            return render_page()

    name = _participant_name(reg.user)
    if new_test_id and new_test_id == str(reg.test_id):
        messages.info(
            request,
            f"{name} is already registered for {new_test.title} on this test date; "
            "nothing was changed.",
        )
        return render_page()
    if TestRegistration.objects.filter(
        user=reg.user, test=new_test, test_date=test_date
    ).exclude(pk=reg.pk).exists():
        messages.error(
            request,
            f"{name} is already registered for {new_test.title} on this test date; "
            "nothing was changed.",
        )
        return render_page()

    reg.test = new_test
    reg.save(update_fields=["test"])
    messages.success(
        request,
        f"{name}'s registration on this test date was moved to {new_test.title}.",
    )
    return redirect_page()
