from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_course_context, get_current_user
from app.models import (
    Course,
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    LearningGoalProgress,
    Material,
    Test,
    TestDate,
    TestRegistration,
    Unit,
    UnitProgress,
    User,
)
from app.services.activity import log_activity
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["courses"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


def _active_runs_for_sidebar(db: Session, course_id: int, user_id: int) -> list[CourseRun]:
    """Return active runs where this user is the assigned instructor (for sidebar nav)."""
    return (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == course_id,
            CourseRun.status == "active",
            CourseRun.instructor_id == user_id,
        )
        .all()
    )


# ---- Course list ----

@router.get("/", response_class=HTMLResponse)
def course_list(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    messages = get_and_clear_flash(request, response)
    from app.models import CourseUser
    course_users = (
        db.query(CourseUser)
        .filter(CourseUser.user_id == current_user.id)
        .all()
    )
    enrolled_course_ids = {cu.course_id for cu in course_users}
    all_courses = db.query(Course).order_by(Course.title).all()

    courses_with_access = []
    courses_without_access = []
    for c in all_courses:
        if c.id in enrolled_course_ids:
            courses_with_access.append(c)
        else:
            courses_without_access.append(c)

    return _templates().TemplateResponse(
        request,
        "courses/course_list.html",
        {
            "request": request,
            "current_user": current_user,
            "courses_with_access": courses_with_access,
            "courses_without_access": courses_without_access,
            "messages": messages,
        },
    )


# ---- Course overview ----

@router.get("/{slug}", response_class=HTMLResponse)
def course_overview(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)
    active_runs_instructor = _active_runs_for_sidebar(db, ctx.course.id, current_user.id)

    if not ctx.has_course_access:
        # Check if already requested
        existing_request = (
            db.query(CourseAccessRequest)
            .filter(
                CourseAccessRequest.user_id == current_user.id,
                CourseAccessRequest.course_id == ctx.course.id,
            )
            .first()
        )
        return _templates().TemplateResponse(
            request,
            "courses/request_access.html",
            {
                "request": request,
                "current_user": current_user,
                "course": ctx.course,
                "existing_request": existing_request,
                "messages": messages,
                "csrf_token": csrf_token,
            },
        )

    calc = ProgressCalculator(db, ctx.course)
    unit_infos = calc.get_unit_progress_for_user(current_user.id)
    test_infos = calc.get_test_progress_for_user(current_user.id)

    return _templates().TemplateResponse(
        request,
        "courses/course_overview.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "unit_infos": unit_infos,
            "test_infos": test_infos,
            "messages": messages,
            "csrf_token": csrf_token,
            "active_runs_instructor": active_runs_instructor,
        },
    )


# ---- Request access ----

@router.get("/{slug}/request-access", response_class=HTMLResponse)
def request_access_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
):
    if ctx.has_course_access:
        return RedirectResponse(url=f"/courses/{ctx.course.slug}", status_code=302)

    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)

    # Always render the form, regardless of any existing pending request —
    # matches Go/Java's RequestAccessGet, which ignores request state here so
    # the navigate-then-submit test flow behaves consistently.
    return _templates().TemplateResponse(
        request,
        "courses/request_access.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "existing_request": None,
            "messages": messages,
            "csrf_token": csrf_token,
        },
    )


@router.post("/{slug}/request-access")
async def request_access(
    slug: str,
    request: Request,
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course = db.query(Course).filter(Course.slug == slug).first()
    if not course:
        raise HTTPException(status_code=404)

    existing = (
        db.query(CourseAccessRequest)
        .filter(
            CourseAccessRequest.user_id == current_user.id,
            CourseAccessRequest.course_id == course.id,
        )
        .first()
    )
    if not existing:
        req = CourseAccessRequest(user_id=current_user.id, course_id=course.id)
        db.add(req)
        db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}", status_code=302)
    add_flash(redirect, request, "Access request submitted. You will be notified when approved.", "success")
    return redirect


# ---- Units list ----

@router.get("/{slug}/units", response_class=HTMLResponse)
def course_units(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        return RedirectResponse(url=f"/courses/{ctx.course.slug}", status_code=302)

    messages = get_and_clear_flash(request, response)
    calc = ProgressCalculator(db, ctx.course)
    unit_infos = calc.get_unit_progress_for_user(current_user.id)

    return _templates().TemplateResponse(
        request,
        "courses/course_units.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "unit_infos": unit_infos,
            "messages": messages,
            "active_runs_instructor": _active_runs_for_sidebar(db, ctx.course.id, current_user.id),
        },
    )


# ---- Unit detail ----

@router.get("/{slug}/units/{n}", response_class=HTMLResponse)
def unit_detail(
    slug: str,
    n: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        return RedirectResponse(url=f"/courses/{ctx.course.slug}", status_code=302)

    unit = (
        db.query(Unit)
        .filter(Unit.course_id == ctx.course.id, Unit.running_number == n)
        .first()
    )
    if not unit:
        raise HTTPException(status_code=404, detail="Unit not found")

    # Auto-start: create or update UnitProgress
    progress = (
        db.query(UnitProgress)
        .filter(UnitProgress.user_id == current_user.id, UnitProgress.unit_id == unit.id)
        .first()
    )
    if not progress:
        progress = UnitProgress(user_id=current_user.id, unit_id=unit.id, started_at=datetime.utcnow())
        db.add(progress)
        db.commit()
        log_activity(db, current_user.id, ctx.course.id, "UNIT_START", "unit", unit.id)
    elif progress.started_at is None:
        progress.started_at = datetime.utcnow()
        db.commit()
        log_activity(db, current_user.id, ctx.course.id, "UNIT_START", "unit", unit.id)

    # Learning goal progress for this user
    goal_ids = [g.id for g in unit.learning_goals]
    achieved_goal_ids: set[int] = set()
    if goal_ids:
        records = (
            db.query(LearningGoalProgress)
            .filter(
                LearningGoalProgress.user_id == current_user.id,
                LearningGoalProgress.learning_goal_id.in_(goal_ids),
            )
            .all()
        )
        achieved_goal_ids = {r.learning_goal_id for r in records}

    # Progress calculator for due date
    calc = ProgressCalculator(db, ctx.course)
    unit_infos = calc.get_unit_progress_for_user(current_user.id)
    unit_info = next((ui for ui in unit_infos if ui.unit.id == unit.id), None)

    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)

    # Prev/next units
    all_units = ctx.course.units
    current_idx = next((i for i, u in enumerate(all_units) if u.id == unit.id), 0)
    prev_unit = all_units[current_idx - 1] if current_idx > 0 else None
    next_unit = all_units[current_idx + 1] if current_idx < len(all_units) - 1 else None

    return _templates().TemplateResponse(
        request,
        "courses/unit_detail.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "unit": unit,
            "progress": progress,
            "achieved_goal_ids": achieved_goal_ids,
            "unit_info": unit_info,
            "prev_unit": prev_unit,
            "next_unit": next_unit,
            "messages": messages,
            "csrf_token": csrf_token,
            "active_runs_instructor": _active_runs_for_sidebar(db, ctx.course.id, current_user.id),
        },
    )


# ---- Mark unit complete ----

@router.post("/{slug}/units/{n}/complete")
async def unit_complete(
    slug: str,
    n: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.has_course_access:
        raise HTTPException(status_code=403)

    unit = (
        db.query(Unit)
        .filter(Unit.course_id == ctx.course.id, Unit.running_number == n)
        .first()
    )
    if not unit:
        raise HTTPException(status_code=404)

    # Check all learning goals are achieved (or no goals)
    goal_ids = [g.id for g in unit.learning_goals]
    if goal_ids:
        achieved = (
            db.query(LearningGoalProgress)
            .filter(
                LearningGoalProgress.user_id == current_user.id,
                LearningGoalProgress.learning_goal_id.in_(goal_ids),
            )
            .count()
        )
        if achieved < len(goal_ids):
            redirect = RedirectResponse(url=f"/courses/{slug}/units/{n}", status_code=302)
            add_flash(redirect, request, "Please mark all learning goals before completing this unit.", "warning")
            return redirect

    progress = (
        db.query(UnitProgress)
        .filter(UnitProgress.user_id == current_user.id, UnitProgress.unit_id == unit.id)
        .first()
    )
    if not progress:
        progress = UnitProgress(user_id=current_user.id, unit_id=unit.id, started_at=datetime.utcnow())
        db.add(progress)

    if not progress.finished_at:
        progress.finished_at = datetime.utcnow()
        db.commit()
        log_activity(db, current_user.id, ctx.course.id, "UNIT_FINISH", "unit", unit.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/units", status_code=302)
    add_flash(redirect, request, f"Unit {n} marked as complete!", "success")
    return redirect


# ---- Mark learning goal ----

@router.post("/{slug}/units/{n}/goals/{goal_id}/mark")
async def mark_goal(
    slug: str,
    n: int,
    goal_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.has_course_access:
        raise HTTPException(status_code=403)

    # Verify goal belongs to unit in course
    unit = (
        db.query(Unit)
        .filter(Unit.course_id == ctx.course.id, Unit.running_number == n)
        .first()
    )
    if not unit:
        raise HTTPException(status_code=404)

    goal = next((g for g in unit.learning_goals if g.id == goal_id), None)
    if not goal:
        raise HTTPException(status_code=404)

    # Upsert (idempotent)
    existing = (
        db.query(LearningGoalProgress)
        .filter(
            LearningGoalProgress.user_id == current_user.id,
            LearningGoalProgress.learning_goal_id == goal_id,
        )
        .first()
    )
    if not existing:
        record = LearningGoalProgress(user_id=current_user.id, learning_goal_id=goal_id)
        db.add(record)
        db.commit()
        log_activity(db, current_user.id, ctx.course.id, "LEARNING_GOAL_COMPLETE", "learning_goal", goal_id)

    return RedirectResponse(url=f"/courses/{slug}/units/{n}", status_code=302)


# ---- Material click ----

@router.post("/{slug}/units/{n}/materials/{material_id}/click")
async def material_click(
    slug: str,
    n: int,
    material_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.has_course_access:
        raise HTTPException(status_code=403)

    material = db.get(Material, material_id)
    if not material:
        raise HTTPException(status_code=404)

    log_activity(db, current_user.id, ctx.course.id, "MATERIAL_CLICK", "material", material_id)

    if material.link:
        return RedirectResponse(url=material.link, status_code=302)
    return RedirectResponse(url=f"/courses/{slug}/units/{n}", status_code=302)


# ---- Tests page ----

@router.get("/{slug}/tests", response_class=HTMLResponse)
def course_tests(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        return RedirectResponse(url=f"/courses/{ctx.course.slug}", status_code=302)

    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)

    calc = ProgressCalculator(db, ctx.course)
    test_infos = calc.get_test_progress_for_user(current_user.id)

    # Enrollments
    enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == current_user.id,
            CourseRun.course_id == ctx.course.id,
        )
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )
    enrolled_run_ids = {e.course_run_id for e in enrollments}

    # Open course runs for enrollment
    open_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.enrollment_open == True,  # noqa: E712
            ~CourseRun.id.in_(enrolled_run_ids),
        )
        .order_by(CourseRun.start_date)
        .all()
    )

    # All course runs, each paired with this user's enrollment (if any) and
    # test dates, for the per-run card layout.
    all_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.start_date)
        .all()
    )
    enrollment_by_run_id = {e.course_run_id: e for e in enrollments}

    now = datetime.now(tz=BERLIN_TZ)
    registrations = (
        db.query(TestRegistration)
        .join(TestRegistration.test_date)
        .join(TestDate.course_run)
        .filter(TestRegistration.user_id == current_user.id, CourseRun.course_id == ctx.course.id)
        .all()
    )
    registration_by_test_date_id = {r.test_date_id: r for r in registrations}

    future_test_date_ids = set()
    for run in all_runs:
        for td in run.test_dates:
            scheduled_at = td.scheduled_at
            if scheduled_at.tzinfo is None:
                scheduled_at = scheduled_at.replace(tzinfo=BERLIN_TZ)
            if scheduled_at > now:
                future_test_date_ids.add(td.id)

    return _templates().TemplateResponse(
        request,
        "courses/course_tests.html",
        {
            "request": request,
            "current_user": current_user,
            "all_runs": all_runs,
            "enrollment_by_run_id": enrollment_by_run_id,
            "registration_by_test_date_id": registration_by_test_date_id,
            "future_test_date_ids": future_test_date_ids,
            "course": ctx.course,
            "ctx": ctx,
            "test_infos": test_infos,
            "enrollments": enrollments,
            "open_runs": open_runs,
            "messages": messages,
            "csrf_token": csrf_token,
            "active_runs_instructor": _active_runs_for_sidebar(db, ctx.course.id, current_user.id),
        },
    )


# ---- Enroll in course run ----

@router.post("/{slug}/tests/enroll")
async def enroll_in_run(
    slug: str,
    request: Request,
    course_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.is_participant:
        raise HTTPException(status_code=403)

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if not course_run.enrollment_open:
        redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
        add_flash(redirect, request, "Enrollment is closed for this course run.", "error")
        return redirect

    # Check not already enrolled
    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == current_user.id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
        add_flash(redirect, request, "You are already enrolled in this course run.", "warning")
        return redirect

    # Sequence = count of existing enrollments + 1
    existing_count = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == current_user.id,
            CourseRun.course_id == ctx.course.id,
        )
        .count()
    )
    enrollment = CourseRunEnrollment(
        user_id=current_user.id,
        course_run_id=course_run_id,
        sequence=existing_count + 1,
    )
    db.add(enrollment)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
    add_flash(redirect, request, f"Enrolled in {course_run.title}.", "success")
    return redirect


# ---- Unenroll from course run ----

@router.post("/{slug}/tests/unenroll/{enrollment_id}")
async def unenroll_from_run(
    slug: str,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.user_id != current_user.id:
        raise HTTPException(status_code=404)

    # Check no test registrations for this run's test dates
    test_date_ids = [td.id for td in enrollment.course_run.test_dates]
    if test_date_ids:
        reg_count = (
            db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == current_user.id,
                TestRegistration.test_date_id.in_(test_date_ids),
            )
            .count()
        )
        if reg_count > 0:
            redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
            add_flash(redirect, request, "Cannot unenroll: you have test registrations in this course run.", "error")
            return redirect

    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
    add_flash(redirect, request, "Unenrolled from course run.", "success")
    return redirect


# ---- Register for test date ----

@router.post("/{slug}/tests/register")
async def register_for_test(
    slug: str,
    request: Request,
    test_date_id: int = Form(...),
    test_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.is_participant:
        raise HTTPException(status_code=403)

    test_date = db.get(TestDate, test_date_id)
    if not test_date:
        raise HTTPException(status_code=404)

    # Check registration deadline
    now = datetime.now(tz=BERLIN_TZ)
    if test_date.registration_deadline:
        deadline = test_date.registration_deadline
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=BERLIN_TZ)
        if now > deadline:
            redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
            add_flash(redirect, request, "Registration deadline has passed.", "error")
            return redirect

    # Check not already registered for this test
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == current_user.id,
            TestRegistration.test_id == test_id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
        add_flash(redirect, request, "Already registered for this test date.", "warning")
        return redirect

    reg = TestRegistration(
        user_id=current_user.id,
        test_id=test_id,
        test_date_id=test_date_id,
    )
    db.add(reg)
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "TEST_REGISTER", "test_date", test_date_id)

    redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
    add_flash(redirect, request, "Registered for test date.", "success")
    return redirect


# ---- Unregister from test ----

@router.post("/{slug}/tests/unregister/{registration_id}")
async def unregister_from_test(
    slug: str,
    registration_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    reg = db.get(TestRegistration, registration_id)
    if not reg or reg.user_id != current_user.id:
        raise HTTPException(status_code=404)

    # Check test is in the future and no result recorded
    now = datetime.now(tz=BERLIN_TZ)
    scheduled = reg.test_date.scheduled_at
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=BERLIN_TZ)

    if scheduled <= now:
        redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
        add_flash(redirect, request, "Cannot unregister: test date has passed.", "error")
        return redirect

    if reg.result:
        redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
        add_flash(redirect, request, "Cannot unregister: results have been recorded.", "error")
        return redirect

    db.delete(reg)
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "TEST_UNREGISTER", "test_registration", registration_id)

    redirect = RedirectResponse(url=f"/courses/{slug}/tests", status_code=302)
    add_flash(redirect, request, "Unregistered from test date.", "success")
    return redirect


# ---- Help ----

@router.get("/{slug}/help", response_class=HTMLResponse)
def course_help(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        return RedirectResponse(url=f"/courses/{ctx.course.slug}", status_code=302)

    messages = get_and_clear_flash(request, response)
    return _templates().TemplateResponse(
        request,
        "courses/help.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "messages": messages,
        },
    )


# ---- Course run schedule ----

@router.get("/{slug}/schedule", response_class=HTMLResponse)
def course_run_schedule(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        return RedirectResponse(url=f"/courses/{ctx.course.slug}", status_code=302)

    messages = get_and_clear_flash(request, response)

    enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == current_user.id,
            CourseRun.course_id == ctx.course.id,
        )
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )

    return _templates().TemplateResponse(
        request,
        "courses/course_run_schedule.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "enrollments": enrollments,
            "messages": messages,
            "active_runs_instructor": _active_runs_for_sidebar(db, ctx.course.id, current_user.id),
        },
    )
