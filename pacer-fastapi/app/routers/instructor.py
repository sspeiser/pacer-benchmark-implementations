from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import (
    CourseContext,
    can_manage_enrollments,
    get_assigned_runs,
    get_course_context,
    get_current_user,
    require_instructor,
)
from app.models import (
    Course,
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    Test,
    TestDate,
    TestRegistration,
    TestResult,
    User,
)
from app.services.activity import log_activity
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


# Allowed values for a course run's identity attributes and status. The value
# sets for study program and course level are extensible by a future change;
# this change adds no interface for managing them.
STUDY_PROGRAMS: list[str] = ["BIF", "BWI"]
COURSE_LEVELS: list[str] = ["PRO-1", "PRO-2"]
STATUS_OPTIONS: list[tuple[str, str]] = [
    ("active", "Active"),
    ("completed", "Completed"),
    ("demo", "Demo"),
]
STATUS_LABELS: dict[str, str] = dict(STATUS_OPTIONS)
STATUS_CLASSES: dict[str, str] = {"active": "blue", "completed": "green", "demo": "grey"}

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

# Message shown to a non-instructor participant who reaches a run's
# enrollments page, both on opening it and on any attempt to change an
# enrollment (R11).
ENROLLMENTS_ACCESS_MESSAGE = "Only instructors can change enrollments."
# Message shown to a non-instructor participant who reaches a course run
# create/edit page.
COURSE_RUN_ACCESS_MESSAGE = "Only instructors can manage course runs."


def _instructor_candidates(
    db: Session,
    course: Course,
    course_run: CourseRun | None,
) -> list[User]:
    """Candidates for a run's assigned instructor.

    Every staff user of the application together with every instructor of the
    course (Requirement 6), plus the run's currently assigned instructor so it
    is always among the options.
    """
    candidates: dict[int, User] = {}
    for user in db.query(User).filter(User.is_staff == True).all():  # noqa: E712
        candidates[user.id] = user
    course_instructors = (
        db.query(User)
        .join(CourseUser)
        .filter(CourseUser.course_id == course.id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    for user in course_instructors:
        candidates[user.id] = user
    if course_run is not None and course_run.instructor_id is not None:
        current = db.get(User, course_run.instructor_id)
        if current is not None:
            candidates[current.id] = current
    return sorted(candidates.values(), key=lambda u: u.username.lower())


def _parse_excluded_weeks(values: list[str]) -> list[int]:
    """Parse submitted week numbers into a sorted, de-duplicated list of ints."""
    weeks: set[int] = set()
    for value in values:
        try:
            weeks.add(int(value))
        except (ValueError, TypeError):
            continue
    return sorted(weeks)


def _instructor_base_ctx(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
) -> dict:
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)
    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "messages": messages,
        "csrf_token": csrf_token,
        "assigned_runs": get_assigned_runs(db, ctx.course, current_user),
    }


def _require_course_access(
    ctx: CourseContext,
    current_user: User,
) -> None:
    """Refuse users with no course access at all (not just non-instructors).

    A run's enrollments and form pages are visible to anyone with course access
    (participants included) and to staff; users outside the course get 403.
    """
    if not (ctx.has_course_access or current_user.is_staff):
        raise HTTPException(status_code=403, detail="Course access required")


def _refuse_enrollment_change(
    request: Request,
    redirect: RedirectResponse,
) -> RedirectResponse:
    add_flash(redirect, request, ENROLLMENTS_ACCESS_MESSAGE, "error")
    return redirect


# ---- Instructor dashboard ----

@router.get("/{slug}/instructor", response_class=HTMLResponse)
def instructor_dashboard(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # Stats
    participant_count = (
        db.query(CourseUser)
        .filter(CourseUser.course_id == ctx.course.id, CourseUser.is_participant == True)  # noqa: E712
        .count()
    )
    pending_requests = (
        db.query(CourseAccessRequest)
        .filter(CourseAccessRequest.course_id == ctx.course.id)
        .count()
    )
    course_run_count = (
        db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).count()
    )

    base.update(
        {
            "participant_count": participant_count,
            "pending_requests": pending_requests,
            "course_run_count": course_run_count,
        }
    )
    return _templates().TemplateResponse(request, "courses/instructor_dashboard.html", base)


# ---- Participant overview ----

@router.get("/{slug}/instructor/overview")
def instructor_overview(
    slug: str,
    request: Request,
    response: Response,
    format: str = "html",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_participant_overview()

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Name",
                "Email",
                "Pace",
                "Completed Units",
                "Total Units",
                "Passed Tests",
                "Total Tests",
                "Failed Tests",
                "Status",
            ]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.email,
                    p.pace,
                    p.completed_units,
                    p.total_units,
                    p.passed_tests,
                    p.total_tests,
                    p.failed_tests,
                    p.status.value,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={slug}-overview.csv"},
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base["participants"] = participants
    return _templates().TemplateResponse(request, "courses/participant_overview.html", base)


# ---- Access requests ----

@router.get("/{slug}/instructor/requests", response_class=HTMLResponse)
def manage_requests(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    requests_list = (
        db.query(CourseAccessRequest)
        .filter(CourseAccessRequest.course_id == ctx.course.id)
        .order_by(CourseAccessRequest.requested_at)
        .all()
    )
    base["access_requests"] = requests_list
    return _templates().TemplateResponse(request, "courses/manage_access_requests.html", base)


@router.post("/{slug}/instructor/requests/{request_id}/approve")
async def approve_request(
    slug: str,
    request_id: int,
    request: Request,
    pace: str = Form(default="normal"),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    access_req = db.get(CourseAccessRequest, request_id)
    if not access_req or access_req.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    valid_paces = {"sprint", "normal", "marathon"}
    if pace not in valid_paces:
        pace = "normal"

    # Create or update CourseUser
    course_user = (
        db.query(CourseUser)
        .filter(CourseUser.user_id == access_req.user_id, CourseUser.course_id == ctx.course.id)
        .first()
    )
    if course_user:
        course_user.is_participant = True
        course_user.pace = pace
    else:
        course_user = CourseUser(
            user_id=access_req.user_id,
            course_id=ctx.course.id,
            is_participant=True,
            pace=pace,
        )
        db.add(course_user)

    db.delete(access_req)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/requests", status_code=302)
    add_flash(redirect, request, "Access request approved.", "success")
    return redirect


@router.post("/{slug}/instructor/requests/{request_id}/reject")
async def reject_request(
    slug: str,
    request_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    access_req = db.get(CourseAccessRequest, request_id)
    if not access_req or access_req.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    db.delete(access_req)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/requests", status_code=302)
    add_flash(redirect, request, "Access request rejected.", "success")
    return redirect


# ---- Participants management ----

@router.get("/{slug}/instructor/participants", response_class=HTMLResponse)
def manage_participants(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .order_by(CourseUser.granted_at)
        .all()
    )
    base["course_users"] = course_users
    return _templates().TemplateResponse(request, "courses/manage_participants.html", base)


@router.post("/{slug}/instructor/participants/{course_user_id}/remove")
async def remove_participant(
    slug: str,
    course_user_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if course_user.is_instructor:
        # Only set is_participant=False for instructors
        course_user.is_participant = False
        db.commit()
    else:
        db.delete(course_user)
        db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/participants", status_code=302)
    add_flash(redirect, request, "Participant removed.", "success")
    return redirect


@router.post("/{slug}/instructor/participants/{course_user_id}/change-pace")
async def change_pace(
    slug: str,
    course_user_id: int,
    request: Request,
    pace: str = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    valid_paces = {"sprint", "normal", "marathon"}
    if pace not in valid_paces:
        pace = "normal"

    course_user.pace = pace
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/participants", status_code=302)
    add_flash(redirect, request, "Pace updated.", "success")
    return redirect


# ---- Course runs ----

@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = (
        db.query(CourseRun)
        .options(
            selectinload(CourseRun.test_dates),
            selectinload(CourseRun.enrollments),
            selectinload(CourseRun.instructor),
        )
        .filter(CourseRun.course_id == ctx.course.id)
    )

    if status != "all":
        query = query.filter(CourseRun.status == status)
    if scope == "my":
        query = query.filter(CourseRun.instructor_id == current_user.id)

    # Semester descending (newest first), then study program ascending, then
    # course level ascending. A run whose semester is unset sorts last.
    course_runs = (
        query.order_by(
            CourseRun.semester.is_(None).asc(),
            CourseRun.semester.desc(),
            CourseRun.study_program.asc(),
            CourseRun.course_level.asc(),
        )
        .all()
    )

    # Enrolled counts exclude staff-role users and Demo-run enrollments
    # (Requirement 6). A Demo run's own enrollments are Demo enrollments, so
    # they never contribute to any Enrolled total either.
    run_ids = [r.id for r in course_runs]
    demo_run_ids = {r.id for r in course_runs if r.status == "demo"}
    enrolled_counts: dict[int, int] = {rid: 0 for rid in run_ids}
    if run_ids:
        rows = (
            db.query(CourseRunEnrollment.course_run_id, func.count(CourseRunEnrollment.id))
            .join(CourseRunEnrollment.user)
            .filter(
                CourseRunEnrollment.course_run_id.in_(run_ids),
                User.is_staff == False,  # noqa: E712
            )
            .group_by(CourseRunEnrollment.course_run_id)
            .all()
        )
        for run_id, count in rows:
            if run_id not in demo_run_ids:
                enrolled_counts[run_id] = count

    base.update(
        {
            "course_runs": course_runs,
            "enrolled_counts": enrolled_counts,
            "status_filter": status,
            "scope_filter": scope,
            "status_labels": STATUS_LABELS,
            "status_classes": STATUS_CLASSES,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---- Course run create form ----

@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_new_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_course_access(ctx, current_user)
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "form_title": "Create course run",
            "run": None,
            "excluded_weeks": [],
            "instructor_options": _instructor_candidates(db, ctx.course, None),
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "status_options": STATUS_OPTIONS,
            "can_manage": can_manage_enrollments(ctx, current_user),
            "access_message": COURSE_RUN_ACCESS_MESSAGE,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_new_post(
    slug: str,
    request: Request,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: list[str] = Form(default=[]),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302
        )
        add_flash(redirect, request, COURSE_RUN_ACCESS_MESSAGE, "error")
        return redirect

    if status not in STATUS_LABELS:
        status = "active"

    # The semester format rule applies to every status except Demo (R7).
    if status != "demo" and semester.strip() and not SEMESTER_RE.fullmatch(semester.strip()):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302
        )
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    course_run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=semester.strip() or None,
        study_program=study_program.strip() or None,
        course_level=course_level.strip() or None,
        instructor_id=int(instructor) if instructor else None,
        status=status,
        start_date=datetime.strptime(start_date, "%Y-%m-%d").date(),
        end_date=datetime.strptime(end_date, "%Y-%m-%d").date(),
        weeks=weeks,
        excluded_weeks=json.dumps(_parse_excluded_weeks(excluded_weeks)),
        test_date_count=test_date_count,
    )
    db.add(course_run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course run edit form ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def course_run_edit_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_course_access(ctx, current_user)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "form_title": "Edit course run",
            "run": course_run,
            "excluded_weeks": excluded,
            "instructor_options": _instructor_candidates(db, ctx.course, course_run),
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "status_options": STATUS_OPTIONS,
            "can_manage": can_manage_enrollments(ctx, current_user),
            "access_message": COURSE_RUN_ACCESS_MESSAGE,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: list[str] = Form(default=[]),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, COURSE_RUN_ACCESS_MESSAGE, "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if status not in STATUS_LABELS:
        status = course_run.status

    # The semester format rule applies to every status except Demo (R7).
    if status != "demo" and semester.strip() and not SEMESTER_RE.fullmatch(semester.strip()):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    course_run.title = title.strip()
    course_run.semester = semester.strip() or None
    course_run.study_program = study_program.strip() or None
    course_run.course_level = course_level.strip() or None
    course_run.instructor_id = int(instructor) if instructor else None
    course_run.status = status
    course_run.start_date = datetime.strptime(start_date, "%Y-%m-%d").date()
    course_run.end_date = datetime.strptime(end_date, "%Y-%m-%d").date()
    course_run.weeks = weeks
    course_run.excluded_weeks = json.dumps(_parse_excluded_weeks(excluded_weeks))
    course_run.test_date_count = test_date_count
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Course run test dates ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    test_dates = (
        db.query(TestDate)
        .options(selectinload(TestDate.registrations), selectinload(TestDate.test))
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )
    base.update({"course_run": course_run, "test_dates": test_dates})
    return _templates().TemplateResponse(request, "courses/course_run_test_dates.html", base)


# ---- Course run schedule ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule/", response_class=HTMLResponse)
def course_run_schedule_detail(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({"course_run": course_run, "excluded_weeks": excluded})
    return _templates().TemplateResponse(request, "courses/course_run_schedule.html", base)


# ---- Course run overview ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
def course_run_overview(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    format: str = "html",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    participants, next_test_summary = calc.get_run_participant_overview(course_run)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Name",
                "Course Runs",
                "Email",
                "Pace",
                "Completed Units",
                "Total Units",
                "Passed Tests",
                "Total Tests",
                "Test Failures",
                "Open Failures",
                "Days Since Last Attended",
                "Registered Ahead",
                "Status",
            ]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.course_runs_count,
                    p.email,
                    p.pace,
                    p.completed_units,
                    p.total_units,
                    p.passed_tests,
                    p.total_tests,
                    p.total_failed_sittings,
                    p.open_failures if p.open_failures is not None else "",
                    p.days_since_last_attended if p.days_since_last_attended is not None else "",
                    "✓" if p.registered_ahead else "",
                    p.status.label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={slug}-run-{course_run_id}-overview.csv"},
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": next_test_summary,
            "status_labels": STATUS_LABELS,
            "status_classes": STATUS_CLASSES,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Student detail ----

@router.get("/{slug}/instructor/participants/{user_id}/", response_class=HTMLResponse)
def student_detail(
    slug: str,
    user_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A read-only per-student page for the instructor.

    The page shows one participant's whole history in the course — headline
    statistics matching the run overview, the course runs they are enrolled in,
    their finished and in-progress units, and their complete test history. It
    changes nothing: it only presents data that already exists.
    """
    calc = ProgressCalculator(db, ctx.course)
    detail = calc.get_student_detail(user_id)
    if detail is None:
        raise HTTPException(status_code=404)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "student": detail.user,
            "pace": detail.pace,
            "participant": detail.participant,
            "course_run_participations": detail.course_run_participations,
            "finished_units": detail.finished_units,
            "in_progress_units": detail.in_progress_units,
            "test_sittings": detail.test_sittings,
            "next_test": detail.next_test,
            "status_labels": STATUS_LABELS,
            "status_classes": STATUS_CLASSES,
        }
    )
    return _templates().TemplateResponse(request, "courses/student_detail.html", base)


# ---- Course run enrollments ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_course_access(ctx, current_user)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollments = (
        db.query(CourseRunEnrollment)
        .options(selectinload(CourseRunEnrollment.user))
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .order_by(CourseRunEnrollment.enrolled_at, CourseRunEnrollment.id)
        .all()
    )
    enrolled_user_ids = [e.user_id for e in enrollments]

    # The course's participants who are not already in this run.
    available_course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
            ~CourseUser.user_id.in_(enrolled_user_ids),
        )
        .order_by(CourseUser.user_id)
        .all()
    )

    # Move-to-another-run destinations (Requirement 4): for each enrolled
    # participant, every run of the course they are not already enrolled in —
    # never the run they are being moved from, never a run they already hold.
    all_course_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.start_date, CourseRun.id)
        .all()
    )
    enrolled_run_ids_by_user: dict[int, set[int]] = {}
    for e in enrollments:
        enrolled_run_ids_by_user.setdefault(e.user_id, set()).add(e.course_run_id)
    if enrollments:
        other_enrollments = (
            db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.user_id.in_([e.user_id for e in enrollments]))
            .all()
        )
        for e in other_enrollments:
            enrolled_run_ids_by_user.setdefault(e.user_id, set()).add(e.course_run_id)

    move_targets_by_enrollment: dict[int, list[CourseRun]] = {}
    for e in enrollments:
        held = enrolled_run_ids_by_user.get(e.user_id, set())
        move_targets_by_enrollment[e.id] = [r for r in all_course_runs if r.id not in held]

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "available_course_users": available_course_users,
            "move_targets_by_enrollment": move_targets_by_enrollment,
            "can_manage": can_manage_enrollments(ctx, current_user),
            "access_message": ENROLLMENTS_ACCESS_MESSAGE,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enroll/")
async def course_run_enroll(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        return _refuse_enrollment_change(request, redirect)

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id or not course_user.is_participant:
        raise HTTPException(status_code=404)

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, f"Already enrolled in {course_run.title}.", "warning")
        return redirect

    existing_count = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .count()
    )
    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=existing_count + 1,
    )
    db.add(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove/")
async def course_run_enrollment_remove(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        return _refuse_enrollment_change(request, redirect)

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    username = enrollment.user.username
    title = course_run.title
    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {username} from {title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move/")
async def course_run_enrollment_move(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Move a participant from one course run to another.

    The enrollment is re-created on the target run and removed from the source
    run. Test results are independent of enrollments, so every previously
    recorded result stays intact and the participant's progress — read as the
    pass/fail per test number and the completed/failed counts — is unchanged by
    the move (Requirement 3).
    """
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        return _refuse_enrollment_change(request, redirect)

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )

    if target_run.id == course_run_id:
        add_flash(redirect, request, "Cannot move a participant to the run they are already in.", "warning")
        return redirect

    # A participant is never enrolled in the same run twice.
    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == enrollment.user_id,
            CourseRunEnrollment.course_run_id == target_run_id,
        )
        .first()
    )
    if existing:
        add_flash(redirect, request, f"Already enrolled in {target_run.title}.", "warning")
        return redirect

    username = enrollment.user.username
    title = target_run.title

    existing_count = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == target_run_id)
        .count()
    )
    new_enrollment = CourseRunEnrollment(
        user_id=enrollment.user_id,
        course_run_id=target_run_id,
        sequence=existing_count + 1,
    )
    db.add(new_enrollment)
    db.delete(enrollment)
    db.commit()

    add_flash(redirect, request, f"Moved {username} to {title}.", "success")
    return redirect


# ---- Test date generation ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/", response_class=HTMLResponse)
def create_test_dates_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    existing_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    tests = ctx.course.tests

    base.update({"course_run": course_run, "existing_dates": existing_dates, "tests": tests})
    return _templates().TemplateResponse(request, "courses/create_test_dates.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/")
async def create_test_dates_post(
    slug: str,
    course_run_id: int,
    request: Request,
    first_date: str = Form(...),
    first_time: str = Form(default="09:00"),
    interval: int = Form(default=4),
    number_of_tests: int = Form(...),
    remove_existing: bool = Form(default=False),
    skip_date_1: str = Form(default=""),
    skip_date_2: str = Form(default=""),
    skip_date_3: str = Form(default=""),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Parse start datetime
    try:
        start_dt = datetime.strptime(f"{first_date} {first_time}", "%Y-%m-%d %H:%M")
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/", status_code=302
        )
        add_flash(redirect, request, "Invalid date/time format.", "error")
        return redirect

    skip_dates: set[str] = set()
    for sd in [skip_date_1, skip_date_2, skip_date_3]:
        if sd.strip():
            skip_dates.add(sd.strip())

    if remove_existing:
        existing = (
            db.query(TestDate)
            .filter(TestDate.course_run_id == course_run_id)
            .all()
        )
        for td in existing:
            db.delete(td)
        db.flush()

    tests = ctx.course.tests
    generated = 0
    current_dt = start_dt

    for i in range(number_of_tests):
        # Skip specified dates
        while current_dt.strftime("%Y-%m-%d") in skip_dates:
            current_dt += timedelta(weeks=interval)

        if generated >= number_of_tests:
            break

        # Registration deadline = midnight before the test
        reg_deadline = datetime(current_dt.year, current_dt.month, current_dt.day, 0, 0, 0) - timedelta(seconds=1)

        # Associate with test if available
        test_id = tests[generated].id if generated < len(tests) else None

        td = TestDate(
            course_run_id=course_run_id,
            test_id=test_id,
            scheduled_at=current_dt,
            registration_deadline=reg_deadline,
        )
        db.add(td)
        generated += 1
        current_dt += timedelta(weeks=interval)

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=302
    )
    add_flash(redirect, request, f"Created {generated} test date(s).", "success")
    return redirect


# ---- Test date export (CSV) ----

@router.get("/{slug}/instructor/test-dates/{test_date_id}/export")
def export_test_date(
    slug: str,
    test_date_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Name", "Email", "Test", "Registered At", "Percentage"])
    for reg in registrations:
        result = reg.result
        percentage: float | str = ""
        if result is not None and result.percentage is not None:
            percentage = result.percentage
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                percentage,
            ]
        )

    output.seek(0)
    filename = f"test-date-{test_date_id}-{test_date.scheduled_at.strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---- Test results ----

@router.get("/{slug}/instructor/test-dates/{test_date_id}/results/", response_class=HTMLResponse)
def test_results_get(
    slug: str,
    test_date_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    registrations = (
        db.query(TestRegistration)
        .options(selectinload(TestRegistration.user), selectinload(TestRegistration.test))
        .filter(TestRegistration.test_date_id == test_date_id)
        .order_by(TestRegistration.registered_at)
        .all()
    )

    # Course participants, for the add-participant control. Every participant is
    # offered; a duplicate for the chosen test on this date is refused on submit.
    course_users = (
        db.query(CourseUser)
        .options(selectinload(CourseUser.user))
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .order_by(CourseUser.user_id)
        .all()
    )

    # Each participant's next not-yet-passed test, keyed by user id: the default
    # selection for the add control (updates as the chosen participant changes)
    # and for each registration row's change-test control.
    calc = ProgressCalculator(db, ctx.course)
    next_test_by_user = {
        user_id: (test.id if test else None)
        for user_id, test in calc.get_next_not_yet_passed_tests(
            [cu.user_id for cu in course_users]
        ).items()
    }

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "course_tests": ctx.course.tests,
            "course_users": course_users,
            "next_test_by_user": next_test_by_user,
        }
    )
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


def _resolve_registration_test(
    db: Session,
    course: Course,
    test_id: str,
) -> Test | None:
    """Resolve a submitted test id against the course's tests.

    Returns the matching Test, or None when the submitted value is empty. Raises
    404 when a non-empty value does not name a test of the course.
    """
    if not test_id or not test_id.strip():
        return None
    try:
        test_id_int = int(test_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid test id")
    test = db.get(Test, test_id_int)
    if not test or test.course_id != course.id:
        raise HTTPException(status_code=404)
    return test


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add/")
async def test_results_add_walkin(
    slug: str,
    test_date_id: int,
    request: Request,
    participant_id: int = Form(...),
    test_id: str = Form(default=""),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Register a participant of the course for this test date (a walk-in).

    The registration is created for the chosen test, or for the participant's
    next not-yet-passed test when no test is chosen. It never records a score or
    a pass/fail, and it is available regardless of deadlines or how old the date
    is.
    """
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.user_id == participant_id,
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )

    test = _resolve_registration_test(db, ctx.course, test_id)
    if test is None:
        test = ProgressCalculator(db, ctx.course).get_next_not_yet_passed_test(participant_id)
        if test is None:
            add_flash(
                redirect,
                request,
                f"{course_user.user.username} has passed every test; choose a test explicitly.",
                "warning",
            )
            return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == participant_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        add_flash(
            redirect,
            request,
            f"{course_user.user.username} is already registered for {test.title} on this date.",
            "warning",
        )
        return redirect

    reg = TestRegistration(user_id=participant_id, test_id=test.id, test_date_id=test_date_id)
    db.add(reg)
    db.commit()

    add_flash(redirect, request, f"Registered {course_user.user.username} for {test.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/{registration_id}/change-test/")
async def test_results_change_test(
    slug: str,
    test_date_id: int,
    registration_id: int,
    request: Request,
    test_id: str = Form(default=""),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Move a registration to a different test of the course on the same date.

    The registration's already-recorded score, pass/fail, attendance and note
    are left intact. When no test is chosen, the registration moves to the
    participant's next not-yet-passed test.
    """
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    reg = db.get(TestRegistration, registration_id)
    if not reg or reg.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )

    test = _resolve_registration_test(db, ctx.course, test_id)
    if test is None:
        test = ProgressCalculator(db, ctx.course).get_next_not_yet_passed_test(reg.user_id)
        if test is None:
            add_flash(
                redirect,
                request,
                f"{reg.user.username} has passed every test; choose a test explicitly.",
                "warning",
            )
            return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == reg.user_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
            TestRegistration.id != reg.id,
        )
        .first()
    )
    if existing:
        add_flash(
            redirect,
            request,
            f"{reg.user.username} is already registered for {test.title} on this date.",
            "warning",
        )
        return redirect

    reg.test_id = test.id
    db.commit()

    add_flash(redirect, request, f"Moved {reg.user.username} to {test.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/")
async def test_results_post(
    slug: str,
    test_date_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    form = await request.form()

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    # Validate every entered score. Rows whose score is invalid are skipped so
    # the previously stored value is left untouched; valid rows are saved.
    errors: list[str] = []
    parsed: list[tuple[TestRegistration, bool, float | None, bool | None, str]] = []
    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage_str = str(form.get(percentage_key, ""))
        passed_str = str(form.get(passed_key, ""))
        notes = str(form.get(notes_key, ""))

        percentage: float | None = None
        if percentage_str:
            try:
                percentage = float(percentage_str)
            except ValueError:
                errors.append(
                    f"Score for {reg.user.full_name}: '{percentage_str}' is not a valid number. "
                    "A score must be a number between 0 and 100."
                )
                continue
            if percentage < 0 or percentage > 100:
                errors.append(
                    f"Score for {reg.user.full_name}: {percentage} is outside 0-100. "
                    "A score must be between 0 and 100."
                )
                continue

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        parsed.append((reg, attended, percentage, passed, notes))

    for reg, attended, percentage, passed, notes in parsed:
        if reg.result:
            reg.result.attended = attended
            reg.result.percentage = percentage
            reg.result.passed = passed
            reg.result.notes = notes
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
        else:
            result = TestResult(
                test_registration_id=reg.id,
                attended=attended,
                percentage=percentage,
                passed=passed,
                notes=notes,
                recorded_at=datetime.utcnow(),
                recorded_by_id=current_user.id,
            )
            db.add(result)

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    if errors:
        add_flash(redirect, request, " ".join(errors), "error")
        if parsed:
            add_flash(redirect, request, "Valid results were saved.", "success")
    else:
        add_flash(redirect, request, "Test results saved.", "success")
    return redirect
