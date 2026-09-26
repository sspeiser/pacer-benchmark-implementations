"""
Instructor-specific views for course management.

Most views in this file require instructor role, enforced by
@with_course_context(require_instructor=True). The course run creation/
editing and enrollment views are an exception: they render for any
participant with access, but the mutating controls are only shown to
instructors (or staff) and every change attempt is refused for everyone
else.

The ctx object provides:
- ctx.course: The course being managed
- ctx.is_instructor: Whether the user may manage the course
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
from .forms import SEMESTER_REGEX, CourseRunForm, CreateTestDatesForm
from .models import (
    ActivityLog,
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
from .services import (
    ProgressCalculator,
    log_activity,
    move_registration,
    next_not_passed_test,
    next_not_passed_tests_by_user,
    register_walk_in,
)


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
def student_detail(
    request, slug, user_id, ctx = None
):
    """
    Read-only detail page for one student across their whole history in the course.

    Shows the same headline statistics as the run overview, the course runs the
    student has been enrolled in, their finished and in-progress units, and their
    full test history (every registration, with recorded attendance, score,
    pass/fail and note where one exists). It only presents information.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_user = get_object_or_404(
        CourseUser, user_id=user_id, course=course, is_participant=True
    )
    student = course_user.user

    from .services.progress import ParticipantOverviewRow, ParticipantStatus

    calc = ProgressCalculator(course)
    row = next(
        (p for p in calc.get_instructor_overview() if p.user_id == student.id),
        None,
    )
    if row is None:
        row = ParticipantOverviewRow(
            user_id=student.id,
            username=student.username,
            first_name=student.first_name,
            last_name=student.last_name,
            email=student.email,
            pace=course_user.pace or "normal",
            earliest_course_run=None,
            units_completed=0,
            units_due=0,
            tests_completed=0,
            tests_due=0,
            tests_failed=0,
            next_unit_number=None,
            next_unit_title=None,
            next_test_number=None,
            next_test_title=None,
            overdue_units=0,
            overdue_tests=0,
            status=ParticipantStatus.GREEN,
        )

    enrollments = (
        CourseRunEnrollment.objects.filter(
            user=student, course_run__course=course
        )
        .select_related("course_run")
        .order_by("sequence", "course_run__start_date")
    )

    progress_records = list(
        UnitProgress.objects.filter(user=student, unit__course=course)
        .select_related("unit")
        .order_by("unit__running_number")
    )
    finished_units = [p for p in progress_records if p.finished_at]
    in_progress_units = [
        p for p in progress_records if p.started_at and not p.finished_at
    ]

    registrations = list(
        TestRegistration.objects.filter(user=student, test__course=course)
        .select_related("test", "test_date", "result")
        .order_by("test__running_number", "test_date__scheduled_at")
    )

    return render(
        request,
        "courses/student_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_participants",
            "student": student,
            "row": row,
            "enrollments": enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "registrations": registrations,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def manage_course_runs(
    request, slug, ctx = None
):
    """
    List every course run of the course in one table.

    Defaults to showing every run (every status, every instructor); a status
    filter and a scope (my runs / all runs) narrow the table. Rows are sorted
    by semester descending, then study program, then course level.
    """
    assert ctx is not None

    status_filter = request.GET.get("status", "all")
    scope = request.GET.get("scope", "all")

    course_runs = (
        CourseRun.objects.filter(course=ctx.course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            num_enrolled=Count(
                "enrollments",
                filter=Q(enrollments__user__is_staff=False)
                & ~Q(enrollments__course_run__status=CourseRun.Status.DEMO),
                distinct=True,
            ),
        )
    )

    if status_filter in ("active", "completed", "demo"):
        course_runs = course_runs.filter(status=status_filter)
    if scope == "my":
        course_runs = course_runs.filter(instructor=request.user)

    course_runs = course_runs.order_by("-semester", "study_program", "course_level")

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": course_runs,
            "status_filter": status_filter,
            "scope": scope,
        },
    )


def _validate_semester_format(request, form):
    """
    Enforce the semester format rule unless the run's status is Demo.

    A blank semester is always allowed (it is surfaced as Needs review).
    Adds a message and returns False when the format is violated.
    """
    semester = form.cleaned_data.get("semester", "").strip()
    status = form.cleaned_data.get("status")
    if (
        semester
        and status != CourseRun.Status.DEMO
        and not SEMESTER_REGEX.fullmatch(semester)
    ):
        messages.error(request, "Semester must look like 2026-WS or 2026-SS.")
        return False
    return True


@login_required
@with_course_context()
def create_course_run(
    request, slug, ctx = None
):
    """
    Create a new course run through the in-application form.

    Participants who are not instructors can open the page but see no form
    and are told why; any attempt to submit is refused.
    """
    assert ctx is not None

    if not ctx.is_instructor:
        if request.method == "POST":
            messages.error(request, "Only instructors can change enrollments.")
            return redirect("courses:create_course_run", slug=slug)
        return render(
            request,
            "courses/course_run_form.html",
            {
                "form": CourseRunForm(course=ctx.course),
                "course": ctx.course,
                "ctx": ctx,
                "active_tab": "manage_course_runs",
                "can_manage": False,
            },
        )

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=ctx.course)
        if form.is_valid() and _validate_semester_format(request, form):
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
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "can_manage": ctx.is_instructor,
        },
    )


@login_required
@with_course_context()
def edit_course_run(
    request, slug, course_run_id, ctx = None
):
    """
    Edit an existing course run through the in-application form.

    Participants who are not instructors can open the page but see no form
    and are told why; any attempt to submit is refused.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    if not ctx.is_instructor:
        if request.method == "POST":
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:edit_course_run",
                slug=slug,
                course_run_id=course_run.id,
            )
        return render(
            request,
            "courses/course_run_form.html",
            {
                "form": CourseRunForm(instance=course_run, course=ctx.course),
                "course": ctx.course,
                "ctx": ctx,
                "active_tab": "manage_course_runs",
                "can_manage": False,
            },
        )

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=course_run, course=ctx.course)
        if form.is_valid() and _validate_semester_format(request, form):
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(instance=course_run, course=ctx.course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "can_manage": ctx.is_instructor,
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
                course_run_id=course_run.id,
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
def course_run_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Show one course run's test dates.

    Offers recording results and exporting registrations per test date, plus
    generating new test dates for the run.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    test_dates = (
        TestDate.objects.filter(course_run=course_run)
        .annotate(num_registrations=Count("registrations"))
        .order_by("scheduled_at")
    )

    return render(
        request,
        "courses/course_run_test_dates.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_run": course_run,
            "test_dates": test_dates,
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
                history_entry["percentage"] = past_reg.result.percentage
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


@login_required
@with_course_context(require_instructor=True)
def course_run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    Overview of one course run's enrolled participants.

    Shows the same per-participant figures as the course-wide overview, but
    scoped to exactly the participants enrolled in this run. Supports CSV
    export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_instructor_overview(run=course_run)

    # Next-test summary: for each test of the course, how many of this run's
    # participants have it up next, and how many of those are on a
    # second-or-later try (have at least one failed sitting of it).
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test_summary = []
    for test in tests:
        up_next = 0
        second_or_later = 0
        for p in participants:
            if p.next_test_id == test.id:
                up_next += 1
                if p.open_failures is not None and p.open_failures >= 1:
                    second_or_later += 1
        next_test_summary.append(
            {
                "number": test.running_number,
                "title": test.title,
                "up_next": up_next,
                "second_or_later": second_or_later,
            }
        )

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"course_run_{course_run.id}_overview.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Username",
            "Email",
            "Pace",
            "Units Completed",
            "Units Due",
            "Units %",
            "Tests Completed",
            "Tests Due",
            "Tests %",
            "Test Failures",
            "Open Failures",
            "Days Since Last Attended",
            "Registered Ahead",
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
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.tests_failed_total,
                p.open_failures if p.open_failures is not None else "",
                p.days_since_last_attended if p.days_since_last_attended is not None else "",
                "Yes" if p.registered_ahead else "",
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
        "courses/course_run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "course_run_overview",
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
def course_run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    Manage which course participants are enrolled in one course run.

    Lists the participants enrolled in the run, allows enrolling a course
    participant who is not yet in it and removing one who is.

    Participants who are not instructors can view the roster but get no
    enroll, move or remove controls and are told why; every change attempt
    from them is refused.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        if not ctx.is_instructor:
            messages.error(request, "Only instructors can change enrollments.")
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run.id,
            )

        course_user_id = request.POST.get("course_user_id")
        if course_user_id:
            course_user = get_object_or_404(
                CourseUser,
                id=course_user_id,
                course=course,
                is_participant=True,
            )
            _, created = CourseRunEnrollment.objects.get_or_create(
                user=course_user.user, course_run=course_run
            )
            if created:
                messages.success(
                    request,
                    f"Enrolled {course_user.user.username} in {course_run.title}.",
                )
            else:
                messages.warning(
                    request,
                    f"{course_user.user.username} is already enrolled in {course_run.title}.",
                )
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run.id,
            )

        enrollment_id = request.POST.get("enrollment_id")
        if enrollment_id:
            enrollment = get_object_or_404(
                CourseRunEnrollment, id=enrollment_id, course_run=course_run
            )
            target_run_id = request.POST.get("target_run_id")
            if target_run_id:
                # Move the participant to another run, keeping their results.
                target_run = get_object_or_404(
                    CourseRun, id=target_run_id, course=course
                )
                already_enrolled = CourseRunEnrollment.objects.filter(
                    user=enrollment.user, course_run=target_run
                ).exists()
                if target_run.id == course_run.id or already_enrolled:
                    messages.error(
                        request, "Cannot move participant to that run."
                    )
                else:
                    CourseRunEnrollment.objects.create(
                        user=enrollment.user,
                        course_run=target_run,
                        sequence=enrollment.sequence,
                    )
                    username = enrollment.user.username
                    title = target_run.title
                    enrollment.delete()
                    messages.success(request, f"Moved {username} to {title}.")
            else:
                username = enrollment.user.username
                enrollment.delete()
                messages.success(
                    request,
                    f"Removed {username} from {course_run.title}.",
                )
            return redirect(
                "courses:course_run_enrollments",
                slug=slug,
                course_run_id=course_run.id,
            )

    enrollments = (
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username")
    )

    # Candidate destinations for each enrolled participant: the course's other
    # runs they are not already enrolled in (never the run being moved from).
    other_runs = list(
        CourseRun.objects.filter(course=course)
        .exclude(id=course_run.id)
        .order_by("title")
    )
    enrolled_run_ids_by_user = {}
    for user_id, run_id in CourseRunEnrollment.objects.filter(
        course_run__course=course,
        user_id__in=[e.user_id for e in enrollments],
    ).values_list("user_id", "course_run_id"):
        enrolled_run_ids_by_user.setdefault(user_id, set()).add(run_id)

    for enrollment in enrollments:
        held_run_ids = enrolled_run_ids_by_user.get(enrollment.user_id, set())
        enrollment.candidate_runs = [
            run for run in other_runs if run.id not in held_run_ids
        ]

    enrolled_user_ids = [e.user_id for e in enrollments]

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
            "active_tab": "course_run_enrollments",
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available_participants,
            "can_manage": ctx.is_instructor,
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
        for col_key, _pace_name, _run_offset in pace_configs:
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


def _chosen_test_or_default(request, course, user):
    """
    Resolve the test chosen in the request, defaulting to the participant's
    next not-yet-passed test when none was chosen.

    Adds an error message and returns None when no test can be determined.
    """
    test_id = request.POST.get("test_id", "").strip()
    if test_id:
        return get_object_or_404(Test, id=test_id, course=course)
    test = next_not_passed_test(course, user)
    if test is None:
        messages.error(
            request,
            "Choose a test - this participant has no next not-yet-passed test.",
        )
    return test


def _add_participant_to_test_date(request, course, test_date):
    """
    Register a walk-in participant for a test on this test date.

    The participant is chosen from the course's participants; the test
    defaults to their next not-yet-passed test. Never touches a score.
    """
    course_user_id = request.POST.get("participant_id", "").strip()
    if not course_user_id:
        messages.error(request, "Choose a participant to add.")
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=course, is_participant=True
    )
    user = course_user.user

    test = _chosen_test_or_default(request, course, user)
    if test is None:
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    registration = register_walk_in(test_date, user, test)
    if registration is None:
        messages.error(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    log_activity(
        user,
        course,
        ActivityLog.ActivityType.TEST_REGISTER,
        ActivityLog.EntityType.TEST_REGISTRATION,
        registration.id,
    )
    messages.success(request, f"Registered {user.username} for {test.title}.")
    return redirect(
        "courses:record_test_results",
        slug=course.slug,
        test_date_id=test_date.id,
    )


def _change_registration_test(request, course, test_date):
    """
    Re-point a registration on this test date to another test of the course.

    The registration stays on the same date; only the test changes. Any
    recorded score, pass/fail, attendance and note are left intact.
    """
    registration_id = request.POST.get("registration_id", "").strip()
    if not registration_id:
        messages.error(request, "No registration selected.")
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    registration = get_object_or_404(
        TestRegistration,
        id=registration_id,
        test_date=test_date,
        test__course=course,
    )
    user = registration.user

    test = _chosen_test_or_default(request, course, user)
    if test is None:
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    if not move_registration(registration, test):
        messages.error(
            request,
            f"{user.username} is already registered for {test.title} on this date.",
        )
        return redirect(
            "courses:record_test_results",
            slug=course.slug,
            test_date_id=test_date.id,
        )

    messages.success(
        request, f"Moved {user.username}'s registration to {test.title}."
    )
    return redirect(
        "courses:record_test_results",
        slug=course.slug,
        test_date_id=test_date.id,
    )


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

    Also offers the structural corrections: register a walk-in participant
    and change which test a registration is for. Those take effect
    immediately and never touch a score or a pass/fail value.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "add_participant":
            return _add_participant_to_test_date(request, course, test_date)

        if action == "change_test":
            return _change_registration_test(request, course, test_date)

        errors = []
        saved_count = 0
        registrations = TestRegistration.objects.filter(test_date=test_date)
        for reg in registrations:
            prefix = f"reg_{reg.id}"
            attended = request.POST.get(f"{prefix}_attended") == "on"
            percentage_str = request.POST.get(f"{prefix}_percentage", "").strip()
            passed_str = request.POST.get(f"{prefix}_passed", "")
            notes = request.POST.get(f"{prefix}_notes", "").strip()

            percentage = None
            if percentage_str:
                try:
                    percentage = float(percentage_str)
                except ValueError:
                    errors.append(
                        f"{reg.user.get_full_name() or reg.user.username}: "
                        f"'{percentage_str}' is not a valid number."
                    )
                    continue
                if percentage < 0 or percentage > 100:
                    errors.append(
                        f"{reg.user.get_full_name() or reg.user.username}: "
                        f"{percentage} is outside the valid range 0-100."
                    )
                    continue

            passed = None
            if passed_str in ("passed", "true"):
                passed = True
            elif passed_str in ("failed", "false"):
                passed = False

            TestResult.objects.update_or_create(
                test_registration=reg,
                defaults={
                    "attended": attended,
                    "percentage": percentage,
                    "passed": passed,
                    "notes": notes,
                    "recorded_by": request.user,
                },
            )
            saved_count += 1

        if errors:
            messages.error(
                request,
                "Some results were not saved: " + " ".join(errors),
            )
        if saved_count:
            messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    registrations = list(
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    participants = list(
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username")
    )

    user_ids = [reg.user_id for reg in registrations]
    user_ids.extend(cu.user_id for cu in participants)
    next_tests = next_not_passed_tests_by_user(course, user_ids)

    default_test_id = None
    for cu in participants:
        next_test = next_tests.get(cu.user_id)
        cu.next_test_id = next_test.id if next_test else None
        if cu.next_test_id and default_test_id is None:
            default_test_id = cu.next_test_id

    for reg in registrations:
        next_test = next_tests.get(reg.user_id)
        reg.next_test_id = next_test.id if next_test else None

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "tests": tests,
            "participants": participants,
            "default_test_id": default_test_id,
        },
    )
