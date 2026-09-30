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
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.http import Http404, HttpResponse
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

ENROLLMENT_CHANGE_DENIED = "Only instructors can change enrollments."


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
    Course-run list: every run of the course in one sortable, filterable table.

    Defaults to showing every run (All statuses, All runs).
    A status filter (Active/Completed/Demo/All) and a scope
    (My runs / All runs) narrow the table.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    runs = (
        CourseRun.objects.filter(course=course)
        .select_related("instructor")
        .annotate(
            num_test_dates=Count("test_dates", distinct=True),
            enrolled_count=Count(
                "enrollments",
                distinct=True,
                filter=Q(enrollments__user__is_staff=False),
            ),
        )
    )

    status_filter = request.GET.get("status", "all")
    if status_filter in dict(CourseRun.Status.choices):
        runs = runs.filter(status=status_filter)

    scope = request.GET.get("scope", "all")
    if scope == "my":
        runs = runs.filter(instructor=request.user)

    # Semester descending (unset last), then study program, then course level
    runs = (
        runs.annotate(
            semester_unset=Case(
                When(semester="", then=Value(1)), default=Value(0), output_field=IntegerField()
            )
        )
        .order_by("semester_unset", "-semester", "study_program", "course_level", "title")
    )

    return render(
        request,
        "courses/manage_course_runs.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "course_runs": runs,
            "status_choices": [("all", "All"), *list(CourseRun.Status.choices)],
            "status_filter": status_filter
            if status_filter in dict(CourseRun.Status.choices)
            else "all",
            "scope": scope if scope in ("my", "all") else "all",
        },
    )


@login_required
@with_course_context()
def course_run_create(
    request, slug, ctx = None
):
    """
    Create a new course run through the in-application form.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_DENIED)
        return redirect("courses:detail", slug=slug)

    if request.method == "POST":
        form = CourseRunForm(request.POST, course=course)
        if form.is_valid():
            course_run = form.save(commit=False)
            course_run.course = course
            course_run.save()
            messages.success(request, "Course run created.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "heading": "Create course run",
        },
    )


@login_required
@with_course_context()
def course_run_edit(
    request, slug, course_run_id, ctx = None
):
    """
    Edit an existing course run through the in-application form.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_DENIED)
        return redirect("courses:detail", slug=slug)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    if request.method == "POST":
        form = CourseRunForm(request.POST, instance=course_run, course=course)
        if form.is_valid():
            form.save()
            messages.success(request, "Course run updated.")
            return redirect("courses:manage_course_runs", slug=slug)
    else:
        form = CourseRunForm(instance=course_run, course=course)

    return render(
        request,
        "courses/course_run_form.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "heading": "Edit course run",
        },
    )


@login_required
@with_course_context(require_instructor=True)
def run_overview(
    request, slug, course_run_id, ctx = None
):
    """
    A run's overview: the participants enrolled in this run with the same
    per-participant figures the course-wide overview showed, scoped to
    this run's roster.

    Supports CSV export via ?format=csv.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    calc = ProgressCalculator(course)
    participants = calc.get_run_overview(course_run)

    # Handle CSV export
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        filename = f"{course.slug}_run_{course_run.id}_participants.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'

        writer = csv.writer(response)
        writer.writerow([
            "Name",
            "Course runs",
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
                p.course_runs_count,
                p.username,
                p.email,
                p.pace,
                p.units_completed,
                p.units_due,
                f"{p.units_percentage}%",
                p.tests_completed,
                p.tests_due,
                f"{p.tests_percentage}%",
                p.total_failures,
                "" if p.open_failures is None else p.open_failures,
                "" if p.days_since_last_attended is None else p.days_since_last_attended,
                "Y" if p.registered_ahead else "",
                p.overdue_units,
                p.overdue_tests,
                p.status.label,
            ])

        return response

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    next_test_summary = []
    for test in tests:
        up_next = [p for p in participants if p.next_test_id == test.id]
        next_test_summary.append({
            "test": test,
            "up_next": len(up_next),
            "second_plus": sum(
                1 for p in up_next if p.open_failures and p.open_failures > 0
            ),
        })

    return render(
        request,
        "courses/run_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"course_run_{course_run.id}",
            "active_run": course_run,
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": next_test_summary if participants else [],
        },
    )


@login_required
@with_course_context()
def run_enrollments(
    request, slug, course_run_id, ctx = None
):
    """
    A run's enrollments: who is enrolled in this run, plus the controls
    to enroll a course participant who is not yet in this run and to
    remove one who is.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

    enrolled = list(
        CourseRunEnrollment.objects.filter(course_run=course_run)
        .select_related("user")
        .order_by("user__username", "user__first_name")
    )
    enrolled_user_ids = {e.user_id for e in enrolled}

    # Runs each enrolled user holds, so the move control can offer only
    # runs they are not already enrolled in.
    enrolled_run_ids_by_user = {}
    for entry in CourseRunEnrollment.objects.filter(
        course_run__course=course, user_id__in=enrolled_user_ids
    ).values("user_id", "course_run_id"):
        enrolled_run_ids_by_user.setdefault(entry["user_id"], set()).add(
            entry["course_run_id"]
        )

    course_runs = list(
        CourseRun.objects.filter(course=course).order_by("start_date")
    )

    move_options = {}
    for enrollment in enrolled:
        held = enrolled_run_ids_by_user.get(enrollment.user_id, set())
        candidates = [run for run in course_runs if run.id not in held]
        if candidates:
            move_options[enrollment.id] = candidates

    available_participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .exclude(user_id__in=enrolled_user_ids)
        .order_by("user__username", "user__first_name")
    )

    return render(
        request,
        "courses/run_enrollments.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": f"course_run_{course_run.id}",
            "active_run": course_run,
            "course_run": course_run,
            "enrolled": enrolled,
            "available_participants": available_participants,
            "move_options": move_options,
        },
    )


@login_required
@with_course_context()
def enroll_in_run(
    request, slug, course_run_id, ctx = None
):
    """
    Enroll a course participant (by their course-user id) in this run,
    if not already enrolled.
    """
    assert ctx is not None
    redirect_to = "courses:course_run_enrollments"

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_DENIED)
        return redirect(redirect_to, slug=slug, course_run_id=course_run_id)

    if request.method != "POST":
        return redirect(redirect_to, slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    course_user_id = request.POST.get("course_user_id")
    course_user = get_object_or_404(
        CourseUser, id=course_user_id, course=ctx.course, is_participant=True
    )
    username = course_user.user.username

    existing = CourseRunEnrollment.objects.filter(
        user=course_user.user, course_run=course_run
    ).exists()

    if existing:
        messages.warning(
            request, f"{username} is already enrolled in {course_run.title}."
        )
    else:
        CourseRunEnrollment.objects.create(
            user=course_user.user, course_run=course_run
        )
        messages.success(request, f"Enrolled {username} in {course_run.title}.")

    return redirect(redirect_to, slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def remove_from_run(
    request, slug, course_run_id, enrollment_id, ctx = None
):
    """
    Remove a participant from this run (by their enrollment in it).
    """
    assert ctx is not None
    redirect_to = "courses:course_run_enrollments"

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_DENIED)
        return redirect(redirect_to, slug=slug, course_run_id=course_run_id)

    if request.method != "POST":
        return redirect(redirect_to, slug=slug, course_run_id=course_run_id)

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run=course_run
    )
    username = enrollment.user.username

    enrollment.delete()

    messages.success(request, f"Removed {username} from {course_run.title}.")

    return redirect(redirect_to, slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context()
def move_to_another_run(
    request, slug, enrollment_id, ctx = None
):
    """
    Move a participant from the run they are currently enrolled in to
    another run of the same course. Their test results stay where they
    were recorded; only the enrollment changes.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    enrollment = get_object_or_404(
        CourseRunEnrollment, id=enrollment_id, course_run__course=course
    )
    source_run = enrollment.course_run
    redirect_to = "courses:course_run_enrollments"

    if not ctx.is_instructor:
        messages.error(request, ENROLLMENT_CHANGE_DENIED)
        return redirect(redirect_to, slug=slug, course_run_id=source_run.id)

    if request.method != "POST":
        return redirect(
            redirect_to, slug=slug, course_run_id=source_run.id
        )

    username = enrollment.user.username

    target_run = get_object_or_404(
        CourseRun, id=request.POST.get("target_run_id"), course=course
    )

    if target_run.id == source_run.id or (
        CourseRunEnrollment.objects.filter(
            user=enrollment.user, course_run=target_run
        ).exists()
    ):
        messages.warning(
            request, f"{username} is already enrolled in {target_run.title}."
        )
        return redirect(redirect_to, slug=slug, course_run_id=source_run.id)

    enrollment.delete()
    CourseRunEnrollment.objects.create(
        user=enrollment.user, course_run=target_run
    )
    messages.success(request, f"Moved {username} to {target_run.title}.")

    return redirect(redirect_to, slug=slug, course_run_id=source_run.id)


@login_required
@with_course_context(require_instructor=True)
def participant_detail(
    request, slug, user_id, ctx = None
):
    """
    A participant's whole history in the course: the same headline figures
    the overview shows for them, the course runs they are enrolled in,
    their finished and in-progress units, and their complete test history.
    Reads data only; nothing on this page changes it.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    user = get_object_or_404(get_user_model(), id=user_id)
    if not CourseUser.objects.filter(
        course=course, user=user, is_participant=True
    ).exists():
        raise Http404

    calc = ProgressCalculator(course)
    overview = calc.get_detail_for_user(user)

    runs = (
        CourseRunEnrollment.objects.filter(course_run__course=course, user=user)
        .select_related("course_run")
        .order_by("sequence")
    )

    progress_records = (
        UnitProgress.objects.filter(unit__course=course, user=user)
        .select_related("unit")
        .order_by("unit__running_number")
    )
    finished_units = [
        {"unit": p.unit, "finished_at": p.finished_at}
        for p in progress_records
        if p.finished_at
    ]
    in_progress_units = [
        {"unit": p.unit, "started_at": p.started_at}
        for p in progress_records
        if not p.finished_at and p.started_at
    ]

    sittings = (
        TestRegistration.objects.filter(user=user, test__course=course)
        .select_related("test", "test_date", "result")
        .order_by("test_date__scheduled_at", "test__running_number")
    )

    return render(
        request,
        "courses/participant_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "participant": user,
            "overview": overview,
            "runs": runs,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "sittings": sittings,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def create_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    Test-date generation for a course run (now lived under the run's own
    test-dates page).
    """
    return redirect("courses:run_test_dates", slug=slug, course_run_id=course_run_id)


@login_required
@with_course_context(require_instructor=True)
def run_test_dates(
    request, slug, course_run_id, ctx = None
):
    """
    A run's test dates: the list of test dates in the run plus the form
    for generating new ones. Each test date offers recording results and
    exporting registrations.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=course)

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
            messages.success(request, "Test dates created.")
            return redirect(
                "courses:run_test_dates", slug=slug, course_run_id=course_run_id
            )
    else:
        form = CreateTestDatesForm(
            initial={
                "interval": 2,
                "number_of_tests": course_run.test_date_count,
            }
        )

    test_dates = (
        course_run.test_dates.annotate(num_registrations=Count("registrations", distinct=True))
    )

    return render(
        request,
        "courses/run_test_dates.html",
        {
            "form": form,
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "active_run": course_run,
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
            "active_run": course_run,
            "weeks": weeks,
            "columns": columns,
            "course_run": course_run,
        },
    )


def _next_not_passed_test(course, user):
    """
    The lowest-numbered test in the course for which this user has no
    recorded passing result (attended and passed). None if the user has
    a passing result for every test.

    """
    passed_test_ids = TestRegistration.objects.filter(
        user=user,
        test__course=course,
        result__attended=True,
        result__passed=True,
    ).values_list("test_id", flat=True)
    return (
        Test.objects.filter(course=course)
        .exclude(id__in=passed_test_ids)
        .order_by("running_number")
        .first()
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

    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    registrations = (
        TestRegistration.objects.filter(test_date=test_date)
        .select_related("user", "test", "result")
        .order_by("user__last_name", "user__first_name", "user__username")
    )

    if request.method == "POST":
        errors = []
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
                        f"Score for {reg.user.get_full_name() or reg.user.username}: "
                        f"'{percentage_str}' is not a valid number."
                    )
                    continue
                if not 0 <= percentage <= 100:
                    errors.append(
                        f"Score for {reg.user.get_full_name() or reg.user.username}: "
                        f"{percentage_str} is outside the allowed range (0-100), "
                        f"scores are entered as a percentage."
                    )
                    continue

            passed = None
            if passed_str == "true":
                passed = True
            elif passed_str == "false":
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

        if errors:
            for message in errors:
                messages.error(request, message)
            messages.error(
                request,
                "Some results could not be saved; the affected scores were left unchanged.",
            )
        else:
            messages.success(request, "Test results saved successfully.")
        return redirect(
            "courses:record_test_results",
            slug=slug,
            test_date_id=test_date_id,
        )

    rows = [
        (reg, _next_not_passed_test(course, reg.user))
        for reg in registrations
    ]

    participants = (
        CourseUser.objects.filter(course=course, is_participant=True)
        .select_related("user")
        .order_by("user__username", "user__first_name")
    )

    tests = course.tests.all()

    return render(
        request,
        "courses/instructor/record_test_results.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "manage_course_runs",
            "test_date": test_date,
            "registrations": registrations,
            "rows": rows,
            "participants": participants,
            "tests": tests,
        },
    )


@login_required
@with_course_context(require_instructor=True)
def add_test_date_registration(
    request, slug, test_date_id, ctx = None
):
    """
    Register a course participant for a test on this test date (walk-in).

    If no specific test is chosen, use the participant's next
    not-yet-passed test. Never creates or alters a score or pass/fail
    and is not limited by any registration deadline.

    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    redirect_to = "courses:record_test_results"
    redirect_kwargs = {"slug": slug, "test_date_id": test_date_id}

    if request.method != "POST":
        return redirect(redirect_to, **redirect_kwargs)

    test_date = get_object_or_404(
        TestDate, id=test_date_id, course_run__course=course
    )

    course_user = get_object_or_404(
        CourseUser,
        id=request.POST.get("course_user_id"),
        course=course,
        is_participant=True,
    )
    user = course_user.user
    username = user.username

    test_id = request.POST.get("test_id", "").strip()
    if test_id:
        test = get_object_or_404(Test, id=test_id, course=course)
    else:
        test = _next_not_passed_test(course, user)
        if test is None:
            messages.error(
                request,
                f"{username} has no next not-yet-passed test; choose a test explicitly.",
            )
            return redirect(redirect_to, **redirect_kwargs)

    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        messages.warning(
            request,
            f"{username} is already registered for {test.title} on this test date.",
        )
        return redirect(redirect_to, **redirect_kwargs)

    TestRegistration.objects.create(
        user=user, test=test, test_date=test_date
    )
    messages.success(request, f"Registered {username} for {test.title}.")

    return redirect(redirect_to, **redirect_kwargs)


@login_required
@with_course_context(require_instructor=True)
def change_registration_test(
    request, slug, test_date_id, registration_id, ctx = None
):
    """
    Change which test a registration is for; it stays on the same
    test date and any already-recorded result stays attached.

    If no specific test is chosen, move it to the participant's next
    not-yet-passed test.

    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    redirect_to = "courses:record_test_results"
    redirect_kwargs = {"slug": slug, "test_date_id": test_date_id}

    if request.method != "POST":
        return redirect(redirect_to, **redirect_kwargs)

    registration = get_object_or_404(
        TestRegistration,
        id=registration_id,
        test_date__course_run__course=course,
    )
    if registration.test_date_id != test_date_id:
        raise Http404
    username = registration.user.username

    test_id = request.POST.get("test_id", "").strip()
    if test_id:
        test = get_object_or_404(Test, id=test_id, course=course)
    else:
        test = _next_not_passed_test(course, registration.user)
        if test is None:
            messages.error(
                request,
                f"{username} has no next not-yet-passed test; choose a test explicitly.",
            )
            return redirect(redirect_to, **redirect_kwargs)

    if TestRegistration.objects.filter(
        user=registration.user,
        test=test,
        test_date=registration.test_date,
    ).exclude(pk=registration.pk).exists():
        messages.warning(
            request,
            f"{username} is already registered for {test.title} on this test date.",
        )
        return redirect(redirect_to, **redirect_kwargs)

    registration.test = test
    registration.save(update_fields=["test"])
    messages.success(
        request, f"Moved {username}'s registration to {test.title}."
    )

    return redirect(redirect_to, **redirect_kwargs)
