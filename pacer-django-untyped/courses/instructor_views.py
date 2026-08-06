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
from django.db.models import Count, Q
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
    UnitProgress,
)
from .services import ProgressCalculator
from .services.progress import ParticipantStatus


@login_required
@with_course_context(require_instructor=True)
def instructor_dashboard(request, slug, ctx=None):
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

    pace_breakdown = {item["pace"]: item["count"] for item in participants_by_pace}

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
def manage_access_requests(request, slug, ctx=None):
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
def approve_access_request(request, slug, request_id, ctx=None):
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
def reject_access_request(request, slug, request_id, ctx=None):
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
def manage_participants(request, slug, ctx=None):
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
def remove_participant(request, slug, course_user_id, ctx=None):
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
def change_participant_pace(request, slug, course_user_id, ctx=None):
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
def manage_course_runs(request, slug, ctx=None):
    """
    Course-run list: every run of the course in one sortable table.

    Defaults to showing every run (every status, every instructor). A status
    filter and a scope (my runs / all runs) narrow it.
    """
    assert ctx is not None

    course_runs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            num_enrolled=Count(
                "enrollments",
                filter=Q(enrollments__user__is_staff=False),
                distinct=True,
            ),
        )
    )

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

    course_runs = course_runs.order_by("-semester", "study_program", "course_level")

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
def create_course_run(request, slug, ctx=None):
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
def edit_course_run(request, slug, course_run_id, ctx=None):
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
def course_run_test_dates(request, slug, course_run_id, ctx=None):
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
def course_run_overview(request, slug, course_run_id, ctx=None):
    """
    A run's own overview: exactly the participants enrolled in this run,
    with the same per-participant figures the course-wide overview shows.

    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview(course_run=course_run)

    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_{course_run.id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow(
            [
                "Name",
                "Username",
                "Email",
                "Units Completed",
                "Units Due",
                "Units %",
                "Tests Completed",
                "Tests Due",
                "Tests %",
                "Tests Failed",
                "Next Unit",
                "Next Test",
                "Status",
            ]
        )

        for p in participants:
            writer.writerow(
                [
                    p.display_name,
                    p.username,
                    p.email,
                    p.units_completed,
                    p.units_due,
                    f"{p.units_percentage}%",
                    p.tests_completed,
                    p.tests_due,
                    f"{p.tests_percentage}%",
                    p.tests_failed,
                    f"Unit {p.next_unit_number}" if p.next_unit_number else "",
                    f"Test {p.next_test_number}" if p.next_test_number else "",
                    p.status.label,
                ]
            )

        return response

    total = len(participants)
    green_count = sum(1 for p in participants if p.status.name == "GREEN")
    yellow_count = sum(1 for p in participants if p.status.name == "YELLOW")
    red_count = sum(1 for p in participants if p.status.name == "RED")

    # Next-test distribution across this run's participants: for each test of
    # the course, how many have it up next and how many of those are on a
    # second-or-later try (have already failed it).
    tests = Test.objects.filter(course=course).order_by("running_number")
    next_test_summary = []
    for test in tests:
        up_next = [p for p in participants if p.next_test_number == test.running_number]
        second_plus = sum(1 for p in up_next if p.open_failures and p.open_failures > 0)
        next_test_summary.append(
            {
                "number": test.running_number,
                "title": test.title,
                "up_next": len(up_next),
                "second_plus": second_plus,
            }
        )

    return render(
        request,
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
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
@with_course_context()
def course_run_enrollments(request, slug, course_run_id, ctx=None):
    """
    A run's enrollments page: lists the participants enrolled in this run and
    offers enrolling a course participant not yet in the run or removing one.

    Any participant of the course may open this page, but only an instructor of
    the course (or a staff user) may change enrollments. A non-instructor sees
    the roster without the enroll, move or remove controls, and is told why.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )
    enrolled_user_ids = [e.user_id for e in enrollments]

    # Map each enrolled user to their CourseUser id (for the remove action)
    course_user_by_user = {
        cu.user_id: cu
        for cu in CourseUser.objects.filter(
            course=course, user_id__in=enrolled_user_ids
        )
    }

    # Every run of the course, and which runs each participant already holds,
    # so a move offers only runs the participant is not already enrolled in.
    all_runs = list(CourseRun.objects.filter(course=course).order_by("-start_date"))
    runs_by_user = {}
    for enrollment in CourseRunEnrollment.objects.filter(
        course_run__course=course, user_id__in=enrolled_user_ids
    ):
        runs_by_user.setdefault(enrollment.user_id, set()).add(enrollment.course_run_id)

    enrolled_rows = []
    for enrollment in enrollments:
        course_user = course_user_by_user.get(enrollment.user_id)
        held_run_ids = runs_by_user.get(enrollment.user_id, set())
        candidate_runs = [r for r in all_runs if r.id not in held_run_ids]
        enrolled_rows.append(
            {
                "user": enrollment.user,
                "course_user_id": course_user.id if course_user else None,
                "candidate_runs": candidate_runs,
            }
        )

    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .exclude(user_id__in=enrolled_user_ids)
        .select_related("user")
        .order_by("user__username")
    )

    return render(
        request,
        "courses/course_run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "active_run_id": course_run.id,
            "course_run": course_run,
            "enrolled_rows": enrolled_rows,
            "available_participants": available_participants,
        },
    )


@login_required
@with_course_context()
def enroll_in_run(request, slug, course_run_id, ctx=None):
    """Enroll a course participant in this run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if not ctx.is_instructor:
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_user_id = request.POST.get("course_user_id")
    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=course, is_participant=True
    )
    user = course_user.user

    existing = CourseRunEnrollment.objects.filter(
        user=user, course_run=course_run
    ).exists()

    if existing:
        messages.warning(
            request, f"{user.username} is already enrolled in {course_run.title}."
        )
    else:
        CourseRunEnrollment.objects.create(user=user, course_run=course_run)
        messages.success(request, f"Enrolled {user.username} in {course_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def remove_from_run(request, slug, course_run_id, course_user_id, ctx=None):
    """Remove a participant from this run."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if not ctx.is_instructor:
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_user = get_object_or_404(CourseUser, id=course_user_id, course=course)
    user = course_user.user

    enrollment = CourseRunEnrollment.objects.filter(
        user=user, course_run=course_run
    ).first()

    if enrollment:
        enrollment.delete()
        messages.success(request, f"Removed {user.username} from {course_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context()
def move_to_another_run(request, slug, course_run_id, course_user_id, ctx=None):
    """Move a participant from this run to another run of the course.

    The participant's previously recorded results are left untouched: only the
    run enrollment moves, so pass/fail by test number and the aggregate counts
    read the same after the move.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if not ctx.is_instructor:
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    if request.method != "POST":
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    course_user = get_object_or_404(CourseUser, id=course_user_id, course=course)
    user = course_user.user

    target_run = get_object_or_404(
        CourseRun, id=request.POST.get("target_run_id"), course=course
    )

    already_enrolled = CourseRunEnrollment.objects.filter(
        user=user, course_run=target_run
    ).exists()

    if target_run.id == course_run.id or already_enrolled:
        messages.warning(
            request, f"{user.username} is already enrolled in {target_run.title}."
        )
        return redirect(
            "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
        )

    source = CourseRunEnrollment.objects.filter(
        user=user, course_run=course_run
    ).first()
    if source:
        source.delete()

    CourseRunEnrollment.objects.create(user=user, course_run=target_run)
    messages.success(request, f"Moved {user.username} to {target_run.title}.")

    return redirect(
        "courses:course_run_enrollments", slug=slug, course_run_id=course_run_id
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(request, slug, course_run_id, ctx=None):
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
def export_test_date_registrations(request, slug, test_date_id, ctx=None):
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

    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    # Get all registrations for this test date
    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "test_date")
        .order_by("user__username")
    )

    # Get all user IDs to fetch their past registrations
    user_ids = [reg.user_id for reg in registrations]

    # Fetch all past registrations for all users in a single query to avoid N+1
    past_registrations_qs = (
        TestRegistration.objects.filter(
            user_id__in=user_ids,
            test__course=course,
            test_date__scheduled_at__lt=test_date.scheduled_at,
        )
        .select_related("test", "test_date", "result")
        .order_by("user_id", "test_date__scheduled_at")
    )

    # Group past registrations by user_id
    past_registrations_by_user = {}
    for past_reg in past_registrations_qs:
        if past_reg.user_id not in past_registrations_by_user:
            past_registrations_by_user[past_reg.user_id] = []
        past_registrations_by_user[past_reg.user_id].append(past_reg)

    # Create CSV response
    response = HttpResponse(content_type="text/csv")
    filename = (
        f"test_date_{test_date.scheduled_at.strftime('%Y%m%d_%H%M')}_registrations.csv"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    writer = csv.writer(response)

    # Write header
    writer.writerow(
        [
            "User ID",
            "Username",
            "Email",
            "First Name",
            "Last Name",
            "Test Date",
            "Test Number",
            "Test Title",
            "History (JSON)",
        ]
    )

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

        writer.writerow(
            [
                user.id,
                user.username,
                user.email,
                user.first_name,
                user.last_name,
                test_date.scheduled_at.strftime("%Y-%m-%d %H:%M"),
                reg.test.running_number,
                reg.test.title,
                history_json,
            ]
        )

    return response


@login_required
@with_course_context(require_instructor=True)
def participant_overview(request, slug, ctx=None):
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
        writer.writerow(
            [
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
            ]
        )

        for p in participants:
            writer.writerow(
                [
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
                ]
            )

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


def _build_schedule_grid(course, course_run):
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
    non_excluded_weeks = [
        w for w in range(1, weeks_per_run + 1) if w not in excluded_weeks_set
    ]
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
                    logical_week = min(
                        math.ceil((i + 1) * weeks_per_unit), total_actual_weeks
                    )
                else:
                    # Sprint/Normal: use floor
                    logical_week = min(
                        math.floor(i * weeks_per_unit) + 1, total_actual_weeks
                    )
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

    columns = [
        "Sprint",
        "Normal 1",
        "Normal 2",
        "Marathon 1",
        "Marathon 2",
        "Marathon 3",
    ]
    return weeks, columns


@login_required
@with_course_context(require_instructor=True)
def course_run_schedule(
    request,
    slug,
    course_run_id,
    ctx=None,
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


def _passed_test_ids_by_user(course, user_ids):
    """Map each user id to the set of test ids they have a passing result for.

    A passing result is one where the participant attended and was graded as
    having passed.
    """
    passed = TestRegistration.objects.filter(
        user_id__in=user_ids,
        test__course=course,
        result__attended=True,
        result__passed=True,
    ).values_list("user_id", "test_id")

    passed_by_user = {}
    for user_id, test_id in passed:
        passed_by_user.setdefault(user_id, set()).add(test_id)
    return passed_by_user


def _next_unpassed_test(tests, passed_test_ids):
    """Return the lowest-numbered test not among the passed ids, or None."""
    for test in tests:
        if test.id not in passed_test_ids:
            return test
    return None


def _resolve_target_test(test_id, course, user_id, tests):
    """Resolve the test to register/move to.

    An explicit test id chooses that test; an empty choice falls back to the
    participant's next not-yet-passed test. Returns None if nothing resolves.
    """
    if test_id:
        for test in tests:
            if str(test.id) == str(test_id):
                return test
        return None

    passed = _passed_test_ids_by_user(course, [user_id]).get(user_id, set())
    return _next_unpassed_test(tests, passed)


@login_required
@with_course_context(require_instructor=True)
def add_test_registration(
    request,
    slug,
    test_date_id,
    ctx=None,
):
    """Register a walk-in participant for a test on this test date."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    if request.method != "POST":
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    course_user = get_object_or_404(
        CourseUser,
        id=request.POST.get("participant_id"),
        course=course,
        is_participant=True,
    )
    user = course_user.user

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    test = _resolve_target_test(request.POST.get("test_id"), course, user.id, tests)

    if test is None:
        messages.error(request, "Choose a test to register the participant for.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    TestRegistration.objects.create(user=user, test=test, test_date=test_date)
    messages.success(request, f"Registered {user.username} for {test.title}.")
    return redirect("courses:record_test_results", slug=slug, test_date_id=test_date_id)


@login_required
@with_course_context(require_instructor=True)
def change_registration_test(
    request,
    slug,
    test_date_id,
    registration_id,
    ctx=None,
):
    """Change which test an existing registration on this date is for."""
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    if request.method != "POST":
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    registration = get_object_or_404(
        TestRegistration,
        id=registration_id,
        test_date=test_date,
        test__course=course,
    )
    user = registration.user

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    test = _resolve_target_test(request.POST.get("test_id"), course, user.id, tests)

    if test is None:
        messages.error(request, "Choose a test to move the registration to.")
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    if (
        TestRegistration.objects.filter(user=user, test=test, test_date=test_date)
        .exclude(id=registration.id)
        .exists()
    ):
        messages.warning(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results", slug=slug, test_date_id=test_date_id
        )

    registration.test = test
    registration.save(update_fields=["test"])
    messages.success(request, f"Moved {user.username}'s registration to {test.title}.")
    return redirect("courses:record_test_results", slug=slug, test_date_id=test_date_id)


@login_required
@with_course_context(require_instructor=True)
def record_test_results(
    request,
    slug,
    test_date_id,
    ctx=None,
):
    """
    Record or edit test results for all registrations on a test date.

    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    registrations = list(
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    course_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    # Pre-select each row's change-test control at the participant's next
    # not-yet-passed test.
    passed_by_user = _passed_test_ids_by_user(
        course, [reg.user_id for reg in registrations]
    )
    for reg in registrations:
        passed = passed_by_user.get(reg.user_id, set())
        reg.default_test = _next_unpassed_test(tests, passed)

    render_context = {
        "course": course,
        "ctx": ctx,
        "active_tab": "manage_course_runs",
        "test_date": test_date,
        "registrations": registrations,
        "tests": tests,
        "course_participants": course_participants,
    }

    if request.method == "POST":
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
            return render(
                request,
                "courses/instructor/record_test_results.html",
                render_context,
            )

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
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    return render(
        request,
        "courses/instructor/record_test_results.html",
        render_context,
    )


@login_required
@with_course_context(require_instructor=True)
def student_detail(request, slug, user_id, ctx=None):
    """
    Read-only detail page for a student.

    Shows the student's whole history in the course:
    - Statistics (same as run overview shows)
    - Course runs they are enrolled in
    - Unit progress (finished and in-progress units)
    - Test history (all registrations with results)
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    from django.utils import timezone

    # Get the CourseUser for this user in this course
    course_user = get_object_or_404(
        CourseUser.objects.select_related("user"),
        course=course,
        is_participant=True,
        user_id=user_id,
    )
    user = course_user.user

    # Get statistics using ProgressCalculator
    calc = ProgressCalculator(course)

    # Build schedule for this user's pace
    _course_user = CourseUser.objects.get(user=user, course=course, is_participant=True)
    pace = _course_user.pace

    # Get all runs the user is enrolled in (for whole history)
    enrollments = (
        CourseRunEnrollment.objects.filter(user=user, course_run__course=course)
        .select_related("course_run")
        .order_by("sequence")
    )
    course_runs = [e.course_run for e in enrollments]

    # Prepare course runs with sequence numbers for the template
    course_runs_with_sequence = []
    for enrollment in enrollments:
        course_runs_with_sequence.append(
            {
                "run": enrollment.course_run,
                "sequence": enrollment.sequence,
            }
        )

    # Get unit statuses for this user (whole history across all runs)
    unit_statuses = calc.get_statuses_for_user(user, pace=pace)

    # Calculate statistics from unit statuses
    now = timezone.now()
    units_completed = sum(
        1
        for s in unit_statuses
        if s.status.name == "COMPLETED" or s.status.name == "COMPLETED_LATE"
    )

    # Get test registrations and results (whole history)
    all_registrations = (
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
        )
        .select_related("test", "test_date", "result")
        .order_by("test__running_number", "test_date")
    )

    tests_completed = 0
    tests_due_count = 0
    tests_failed = 0
    total_failed_sittings = 0
    open_failures = None
    last_attended_at = None
    registered_ahead = False

    for reg in all_registrations:
        result = reg.result if hasattr(reg, "result") and reg.result else None

        # Count completed tests (passed)
        if result and result.attended and result.passed is True:
            tests_completed += 1

        # Count failed tests
        if result and result.attended and result.passed is False:
            tests_failed += 1
            total_failed_sittings += 1

        # Track last attended
        if result and result.attended and reg.test_date:
            scheduled = reg.test_date.scheduled_at
            if last_attended_at is None or scheduled > last_attended_at:
                last_attended_at = scheduled

    # Calculate days since last attended
    if last_attended_at is not None:
        days_since_last_attended = (now - last_attended_at).days
    else:
        days_since_last_attended = None

    # Count tests due and find next test
    test_schedule = calc._build_test_schedule(pace, runs=course_runs)
    tests_due_count = sum(1 for tid, due in test_schedule.items() if due and due <= now)

    # Get all tests to determine next one
    all_tests = list(Test.objects.filter(course=course).order_by("running_number"))

    passed_test_ids = set()
    for reg in all_registrations:
        result = getattr(reg, "result", None)
        if result and result.attended and result.passed is True:
            passed_test_ids.add(reg.test_id)

    next_test = None
    open_failures_by_test = {}

    # Count failures by test for open_failures calculation
    for reg in all_registrations:
        result = getattr(reg, "result", None)
        if result and result.attended and result.passed is False:
            open_failures_by_test[reg.test_id] = (
                open_failures_by_test.get(reg.test_id, 0) + 1
            )

    for test in all_tests:
        if test.id not in passed_test_ids:
            next_test = test
            break

    # Open failures is the count of failed sittings of the next (not-yet-passed) test
    if next_test is None:
        open_failures = None
    else:
        open_failures = open_failures_by_test.get(next_test.id, 0)

    # Count units due
    unit_schedule = calc._build_schedule(pace, runs=course_runs)
    units_due_count = sum(1 for uid, due in unit_schedule.items() if due and due <= now)

    # Check for registered ahead (any future test registration)
    for reg in all_registrations:
        if reg.test_date and reg.test_date.scheduled_at > now:
            registered_ahead = True
            break

    # Determine overall status based on overdue units/tests
    overdue_units_count = sum(
        1 for s in unit_statuses if s.status.name == "NOT_STARTED"
    )

    if overdue_units_count >= 4 or tests_due_count - tests_completed >= 2:
        status = ParticipantStatus.RED
    elif overdue_units_count >= 2 or (tests_due_count - tests_completed) >= 1:
        status = ParticipantStatus.YELLOW
    else:
        status = ParticipantStatus.GREEN

    # Prepare finished and in-progress units for the template
    finished_units = []
    in_progress_units = []

    for unit_status in unit_statuses:
        if (
            unit_status.status.name == "COMPLETED"
            or unit_status.status.name == "COMPLETED_LATE"
        ):
            finish_date = None
            progress = UnitProgress.objects.filter(
                user=user, unit_id=unit_status.unit_id
            ).first()
            if progress and progress.finished_at:
                finish_date = progress.finished_at
            finished_units.append(
                {
                    "unit_number": unit_status.unit_number,
                    "title": unit_status.unit_title,
                    "finished_at": finish_date,
                }
            )
        elif (
            unit_status.status.name == "IN_PROGRESS"
            or unit_status.status.name == "BEHIND"
        ):
            in_progress_units.append(
                {
                    "unit_number": unit_status.unit_number,
                    "title": unit_status.unit_title,
                }
            )

    # Prepare test history for the template
    test_history = []
    for reg in all_registrations:
        result = getattr(reg, "result", None) if hasattr(reg, "result") else None

        entry = {
            "test_number": reg.test.running_number,
            "test_title": reg.test.title,
            "test_date": reg.test_date.scheduled_at if reg.test_date else None,
            "attended": result.attended if result else False,
            "score_percentage": result.score_percentage
            if result and result.score_percentage is not None
            else None,
            "passed": result.passed if result and result.passed is not None else None,
            "notes": result.notes if result else "",
            "has_result": result is not None,
        }
        test_history.append(entry)

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "student": user,
            "course_runs_count": len(course_runs),
            "pace": pace,
            "units_completed": units_completed,
            "units_due": max(1, units_due_count) if units_due_count > 0 else 0,
            "tests_completed": tests_completed,
            "tests_due": max(1, tests_due_count - tests_completed)
            if tests_due_count > tests_completed
            else 0,
            "total_failed_sittings": total_failed_sittings,
            "open_failures": open_failures,
            "days_since_last_attended": days_since_last_attended,
            "registered_ahead": registered_ahead,
            "next_test": next_test,
            "status": status,
            "course_runs": course_runs,
            "course_runs_with_sequence": course_runs_with_sequence,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "test_history": test_history,
        },
    )
