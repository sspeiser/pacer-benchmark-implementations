"""
Participant views for course interaction.

This module contains views for participants to:
- Browse and access courses
- View and progress through units
- Register for and take tests
- Track their learning progress
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .decorators import with_course_context
from .models import (
    ActivityLog,
    Course,
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    LearningGoal,
    LearningGoalProgress,
    Material,
    Test,
    TestDate,
    TestRegistration,
    Unit,
    UnitProgress,
)
from .services import ProgressCalculator, log_activity

if TYPE_CHECKING:
    from .context import CourseContext


@login_required
def course_list(request: HttpRequest) -> HttpResponse:
    """
    Display courses the user has access to.

    Staff and superusers see all courses. Regular users see only
    courses they're enrolled in as participant or instructor.
    """
    if request.user.is_staff or request.user.is_superuser:
        courses = Course.objects.all()
    else:
        courses = Course.objects.filter(
            Q(course_users__user=request.user, course_users__is_participant=True)
            | Q(course_users__user=request.user, course_users__is_instructor=True)
        ).distinct()

    return render(request, "courses/course_list.html", {"courses": courses})


@login_required
@with_course_context(require_access=False)
def course_detail(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Course overview page.

    Shows course description, quick stats, and recent activity.
    If user doesn't have access, shows request access page.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # If user doesn't have access, show request access page
    if not ctx.has_course_access:
        # Check if already requested
        existing_request = CourseAccessRequest.objects.filter(
            user=request.user, course=course
        ).first()

        return render(
            request,
            "courses/request_access.html",
            {"course": course, "ctx": ctx, "existing_request": existing_request},
        )

    # Get stats for this user
    total_units = Unit.objects.filter(course=course).count()
    completed_units = UnitProgress.objects.filter(
        user=request.user, unit__course=course, finished_at__isnull=False
    ).count()

    total_tests = Test.objects.filter(course=course).count()
    passed_tests = TestRegistration.objects.filter(
        user=request.user,
        test__course=course,
        result__attended=True,
        result__passed=True,
    ).count()

    # Log activity
    log_activity(request.user, course, ActivityLog.ActivityType.UNIT_VIEW)

    return render(
        request,
        "courses/course_overview.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "overview",
            "stats": {
                "total_units": total_units,
                "completed_units": completed_units,
                "total_tests": total_tests,
                "passed_tests": passed_tests,
            },
        },
    )


@login_required
@with_course_context(require_access=False)
def request_course_access(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Show and submit the request-access form.

    GET always shows the form, regardless of an existing pending request, so
    the e2e navigate -> submit flow works consistently. POST creates a
    CourseAccessRequest for instructor review.
    """
    assert ctx is not None
    course = ctx.course
    assert course is not None

    # Don't allow if already has access
    if ctx.has_course_access:
        if request.method == "POST":
            messages.info(request, "You already have access to this course.")
        return redirect("courses:detail", slug=slug)

    if request.method != "POST":
        return render(
            request,
            "courses/request_access.html",
            {"course": course, "ctx": ctx, "existing_request": None},
        )

    # Check if already requested
    existing = CourseAccessRequest.objects.filter(
        user=request.user, course=course
    ).exists()

    if existing:
        messages.warning(request, "You have already requested access to this course.")
    else:
        CourseAccessRequest.objects.create(user=request.user, course=course)
        messages.success(
            request, "Access request submitted. An instructor will review it."
        )

    return redirect("courses:detail", slug=slug)


@login_required
@with_course_context()
def course_units(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    List all units in the course with user progress and status.

    Units are displayed with progress indicators, status, and due dates.
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    # Get unit statuses from ProgressCalculator (includes due dates and status)
    calc = ProgressCalculator(course)
    unit_statuses = calc.get_statuses_for_user(user)
    test_statuses = calc.get_test_statuses_for_user(user)

    # Create lookup dicts by unit/test id for easy access in template
    unit_status_map = {s.unit_id: s for s in unit_statuses}
    test_status_map = {s.test_id: s for s in test_statuses}

    units = (
        Unit.objects.filter(course=course)
        .prefetch_related(
            Prefetch(
                "progress_records",
                queryset=UnitProgress.objects.filter(user=user),
                to_attr="user_progress",
            )
        )
        .order_by("running_number")
    )

    # Load tests for display after units
    tests = (
        Test.objects.filter(course=course)
        .select_related("after_unit")
        .prefetch_related(
            Prefetch(
                "registrations",
                queryset=TestRegistration.objects.filter(user=user).select_related(
                    "result"
                ),
                to_attr="user_registrations",
            )
        )
        .order_by("running_number")
    )

    return render(
        request,
        "courses/course_units.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "units",
            "units": units,
            "tests": tests,
            "unit_status_map": unit_status_map,
            "test_status_map": test_status_map,
        },
    )


@login_required
@with_course_context()
def unit_detail(
    request: HttpRequest, slug: str, unit_number: int, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Display a single unit with learning goals and materials.

    - Learning goals can be marked as achieved (not retracted)
    - Materials are displayed with links
    - Activity is logged
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    unit = get_object_or_404(
        Unit.objects.prefetch_related(
            Prefetch(
                "learning_goals",
                queryset=LearningGoal.objects.prefetch_related(
                    Prefetch(
                        "achievements",
                        queryset=LearningGoalProgress.objects.filter(user=user),
                        to_attr="user_achievement",
                    )
                ).order_by("display_order"),
            ),
            Prefetch("materials", queryset=Material.objects.order_by("display_order")),
            Prefetch(
                "progress_records",
                queryset=UnitProgress.objects.filter(user=user),
                to_attr="user_progress",
            ),
        ),
        course=course,
        running_number=unit_number,
    )

    # Mark unit as started if not already
    progress, created = UnitProgress.objects.get_or_create(
        user=user, unit=unit, defaults={"started_at": timezone.now()}
    )
    if created or not progress.started_at:
        if not progress.started_at:
            progress.started_at = timezone.now()
            progress.save()
        log_activity(
            user,
            course,
            ActivityLog.ActivityType.UNIT_START,
            ActivityLog.EntityType.UNIT,
            unit.id,
        )

    # Log view activity
    log_activity(
        user,
        course,
        ActivityLog.ActivityType.UNIT_VIEW,
        ActivityLog.EntityType.UNIT,
        unit.id,
    )

    # Check if all learning goals are achieved
    total_goals = len(unit.learning_goals.all())
    achieved_goals = sum(
        1 for goal in unit.learning_goals.all() 
        if hasattr(goal, "user_achievement") and goal.user_achievement
    )
    all_goals_complete = total_goals == 0 or achieved_goals == total_goals

    return render(
        request,
        "courses/unit_detail.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "units",
            "unit": unit,
            "progress": progress,
            "all_goals_complete": all_goals_complete,
            "achieved_goals": achieved_goals,
            "total_goals": total_goals,
        },
    )


@login_required
@require_POST
@with_course_context()
def mark_learning_goal(
    request: HttpRequest,
    slug: str,
    unit_number: int,
    goal_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Mark a learning goal as achieved.

    This action cannot be undone by the user.
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    unit = get_object_or_404(Unit, course=course, running_number=unit_number)
    goal = get_object_or_404(LearningGoal, id=goal_id, unit=unit)

    # Create achievement if not exists
    _, created = LearningGoalProgress.objects.get_or_create(
        user=user, learning_goal=goal, defaults={"achieved_at": timezone.now()}
    )

    if created:
        log_activity(
            user,
            course,
            ActivityLog.ActivityType.LEARNING_GOAL_COMPLETE,
            ActivityLog.EntityType.LEARNING_GOAL,
            goal.id,
        )
        messages.success(request, f'Marked "{goal.description[:50]}..." as achieved.')

    return redirect("courses:unit_detail", slug=slug, unit_number=unit_number)


@login_required
@require_POST
@with_course_context()
def mark_unit_complete(
    request: HttpRequest, slug: str, unit_number: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Mark a unit as completed.

    Records the completion timestamp for progress tracking.
    A unit can only be marked as complete if all learning goals have been achieved.
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    unit = get_object_or_404(Unit, course=course, running_number=unit_number)

    # Check if all learning goals have been achieved
    total_goals = unit.learning_goals.count()
    if total_goals > 0:
        achieved_goals = LearningGoalProgress.objects.filter(
            user=user, learning_goal__unit=unit
        ).count()
        
        if achieved_goals < total_goals:
            messages.error(
                request,
                f"You must complete all {total_goals} learning goals before marking this unit as complete. "
                f"You have completed {achieved_goals} out of {total_goals}."
            )
            return redirect("courses:unit_detail", slug=slug, unit_number=unit_number)

    progress, _ = UnitProgress.objects.get_or_create(
        user=user, unit=unit, defaults={"started_at": timezone.now()}
    )

    if not progress.finished_at:
        progress.finished_at = timezone.now()
        progress.save()
        log_activity(
            user,
            course,
            ActivityLog.ActivityType.UNIT_FINISH,
            ActivityLog.EntityType.UNIT,
            unit.id,
        )
        messages.success(request, f"Completed Unit {unit.running_number}: {unit.title}")

    return redirect("courses:unit_detail", slug=slug, unit_number=unit_number)


@login_required
@require_POST
@with_course_context()
def log_material_click(
    request: HttpRequest,
    slug: str,
    unit_number: int,
    material_id: int,
    ctx: CourseContext | None = None,
) -> HttpResponseRedirect:
    """
    Log when a user clicks on a material link.

    Logs the activity and redirects to the material URL.
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    unit = get_object_or_404(Unit, course=course, running_number=unit_number)
    material = get_object_or_404(Material, id=material_id, unit=unit)

    log_activity(
        user,
        course,
        ActivityLog.ActivityType.MATERIAL_CLICK,
        ActivityLog.EntityType.MATERIAL,
        material.id,
        metadata={"material_title": material.title, "material_link": material.link},
    )

    # Redirect to the material link
    if material.link:
        return redirect(material.link)
    return redirect("courses:unit_detail", slug=slug, unit_number=unit_number)


@login_required
@with_course_context()
def course_tests(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Display tests, course runs, and test registration.

    Participants must first enroll in a course run before registering for tests.
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    # Get test statuses from ProgressCalculator (includes due dates and status)
    calc = ProgressCalculator(course)
    test_statuses = calc.get_test_statuses_for_user(user)
    test_status_map = {s.test_id: s for s in test_statuses}

    # Get all tests with user's registrations
    tests = (
        Test.objects.filter(course=course)
        .select_related("after_unit")
        .prefetch_related(
            Prefetch(
                "registrations",
                queryset=TestRegistration.objects.filter(user=user).select_related(
                    "result", "test_date"
                ),
                to_attr="user_registrations",
            )
        )
        .order_by("running_number")
    )

    # Aggregate test results by test number across every run the participant is
    # enrolled in: a pass recorded in one run and a pass recorded in another both
    # count toward the same course progress. A pass in any run wins.
    registrations = list(
        TestRegistration.objects.filter(user=user, test__course=course)
        .select_related("result", "test_date")
        .order_by("-registered_at")
    )
    regs_by_test: dict[int, list[TestRegistration]] = defaultdict(list)
    for reg in registrations:
        regs_by_test[reg.test_id].append(reg)

    test_result_map: dict[int, dict[str, object]] = {}
    for test_id, regs in regs_by_test.items():
        # A pass or fail only counts when the student attended. A result that
        # carries a pass/fail value without attendance is treated as not taken.
        passed_reg = next(
            (
                r
                for r in regs
                if hasattr(r, "result")
                and r.result
                and r.result.attended
                and r.result.passed is True
            ),
            None,
        )
        failed_reg = next(
            (
                r
                for r in regs
                if hasattr(r, "result")
                and r.result
                and r.result.attended
                and r.result.passed is False
            ),
            None,
        )
        if passed_reg is not None:
            test_result_map[test_id] = {
                "has_registration": True,
                "has_result": True,
                "passed": True,
                "is_absent": False,
                "percentage": passed_reg.result.percentage,
                "notes": passed_reg.result.notes or "",
                "test_date": passed_reg.test_date.scheduled_at,
            }
        elif failed_reg is not None:
            test_result_map[test_id] = {
                "has_registration": True,
                "has_result": True,
                "passed": False,
                "is_absent": False,
                "percentage": failed_reg.result.percentage,
                "notes": failed_reg.result.notes or "",
                "test_date": failed_reg.test_date.scheduled_at,
            }
        else:
            absent_reg = next(
                (
                    r
                    for r in regs
                    if hasattr(r, "result")
                    and r.result
                    and r.result.attended is False
                ),
                None,
            )
            is_absent = absent_reg is not None
            test_result_map[test_id] = {
                "has_registration": True,
                "has_result": False,
                "passed": None,
                "is_absent": is_absent,
                "percentage": None,
                "notes": "",
                "test_date": (
                    absent_reg.test_date.scheduled_at
                    if absent_reg is not None
                    else regs[0].test_date.scheduled_at
                ),
            }

    # Get course runs the user is enrolled in
    user_enrollments = CourseRunEnrollment.objects.filter(
        user=user, course_run__course=course
    ).select_related("course_run")
    enrolled_run_ids = [e.course_run_id for e in user_enrollments]

    # Get available course runs (open for enrollment)
    available_runs = (
        CourseRun.objects.filter(course=course, enrollment_open=True)
        .exclude(id__in=enrolled_run_ids)
        .order_by("start_date")
    )

    # Get enrolled course runs with their test dates (all dates, not just future)
    enrolled_runs = (
        CourseRun.objects.filter(id__in=enrolled_run_ids)
        .prefetch_related(
            Prefetch(
                "test_dates",
                queryset=TestDate.objects.prefetch_related(
                    Prefetch(
                        "registrations",
                        queryset=TestRegistration.objects.filter(user=user).select_related(
                            "test", "result"
                        ),
                        to_attr="user_registrations",
                    )
                ).order_by("scheduled_at"),
                to_attr="all_test_dates",
            )
        )
        .order_by("start_date")
    )

    # Current time for template comparisons
    now = timezone.now()

    return render(
        request,
        "courses/course_tests.html",
        {
            "course": course,
            "ctx": ctx,
            "active_tab": "tests",
            "tests": tests,
            "test_status_map": test_status_map,
            "test_result_map": test_result_map,
            "available_runs": available_runs,
            "enrolled_runs": enrolled_runs,
            "now": now,
        },
    )


@login_required
@require_POST
@with_course_context()
def enroll_in_course_run(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Enroll a participant in a course run.

    Only participants can enroll in course runs.
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    if not ctx.is_participant:
        messages.error(request, "Only participants can enroll in course runs.")
        return redirect("courses:tests", slug=slug)

    course_run_id = request.POST.get("course_run_id")
    if not course_run_id:
        messages.error(request, "No course run selected.")
        return redirect("courses:tests", slug=slug)

    course_run = get_object_or_404(
        CourseRun, id=course_run_id, course=course, enrollment_open=True
    )

    # Check if already enrolled
    existing = CourseRunEnrollment.objects.filter(
        user=user, course_run=course_run
    ).exists()

    if existing:
        messages.warning(request, f"You are already enrolled in {course_run.title}.")
    else:
        CourseRunEnrollment.objects.create(user=user, course_run=course_run)
        messages.success(request, f"Enrolled in {course_run.title}.")

    return redirect("courses:tests", slug=slug)


@login_required
@require_POST
@with_course_context()
def unenroll_from_course_run(
    request: HttpRequest, slug: str, enrollment_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Unenroll from a course run (only if no test registrations).

    Prevents unenrollment if user has registered for tests in this run.
    """
    assert ctx is not None
    user = request.user

    enrollment = get_object_or_404(
        CourseRunEnrollment,
        id=enrollment_id,
        user=user,
        course_run__course=ctx.course,
    )

    # Check if user has test registrations in this run
    has_registrations = TestRegistration.objects.filter(
        user=user, test_date__course_run=enrollment.course_run
    ).exists()

    if has_registrations:
        messages.error(
            request, "Cannot unenroll - you have test registrations in this run."
        )
    else:
        run_title = enrollment.course_run.title
        enrollment.delete()
        messages.success(request, f"Unenrolled from {run_title}.")

    return redirect("courses:tests", slug=slug)


@login_required
@require_POST
@with_course_context()
def register_for_test(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Register for a test at a specific test date.

    Creates a TestRegistration linking the user, test, and date.
    Checks registration deadline before allowing registration.
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    test_id = request.POST.get("test_id")
    test_date_id = request.POST.get("test_date_id")

    if not test_id or not test_date_id:
        messages.error(request, "Missing test or test date.")
        return redirect("courses:tests", slug=slug)

    test = get_object_or_404(Test, id=test_id, course=course)
    test_date = get_object_or_404(TestDate, id=test_date_id, course_run__course=course)

    # Check registration deadline
    now = timezone.now()
    if test_date.registration_deadline and now > test_date.registration_deadline:
        messages.error(
            request,
            f"Registration deadline has passed ({test_date.registration_deadline.strftime('%B %d, %Y at %I:%M %p')}).",
        )
        return redirect("courses:tests", slug=slug)

    # Check if already registered
    existing = TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists()

    if existing:
        messages.warning(request, "You are already registered for this test date.")
    else:
        registration = TestRegistration.objects.create(
            user=user, test=test, test_date=test_date
        )
        log_activity(
            user,
            course,
            ActivityLog.ActivityType.TEST_REGISTER,
            ActivityLog.EntityType.TEST_REGISTRATION,
            registration.id,
        )
        messages.success(
            request,
            f'Registered for {test.title} on {test_date.scheduled_at.strftime("%B %d, %Y")}.',
        )

    return redirect("courses:tests", slug=slug)


@login_required
@require_POST
@with_course_context()
def unregister_from_test(
    request: HttpRequest, slug: str, registration_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Unregister from a test date.

    Prevents unregistration if:
    - A test result has been recorded
    - The test has already started
    """
    assert ctx is not None
    user = request.user
    course = ctx.course
    assert course is not None

    registration = get_object_or_404(
        TestRegistration, id=registration_id, user=user, test__course=course
    )

    # Check if there's already a result
    if hasattr(registration, "result"):
        messages.error(request, "Cannot unregister - test result already recorded.")
        return redirect("courses:tests", slug=slug)

    # Check if test has started
    now = timezone.now()
    if registration.test_date.scheduled_at <= now:
        messages.error(request, "Cannot unregister - test has already started.")
        return redirect("courses:tests", slug=slug)

    # Allow deregistration before the test starts (no deadline check for deregistration)
    test_title = registration.test.title
    registration_id_for_log = registration.id
    registration.delete()
    log_activity(
        user,
        course,
        ActivityLog.ActivityType.TEST_UNREGISTER,
        ActivityLog.EntityType.TEST_REGISTRATION,
        registration_id_for_log,
    )
    messages.success(request, f"Unregistered from {test_title}.")

    return redirect("courses:tests", slug=slug)


@login_required
@with_course_context()
def course_help(
    request: HttpRequest, slug: str, ctx: CourseContext | None = None
) -> HttpResponse:
    """
    Display help page explaining how Pacer works.

    Shows pace levels, due date calculation, and status colors.
    Instructors see additional information about the overview and schedule.
    """
    assert ctx is not None

    return render(
        request,
        "courses/help.html",
        {
            "course": ctx.course,
            "ctx": ctx,
            "active_tab": "help",
        },
    )

