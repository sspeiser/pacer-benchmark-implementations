from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, selectinload

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import (
    CourseContext,
    can_manage_enrollments,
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
    Unit,
    UnitProgress,
    User,
)
from app.services.activity import log_activity
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


def _instructor_base_ctx(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
) -> dict:
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)
    instructor_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.instructor_id == current_user.id,
            CourseRun.status == "active",
        )
        .order_by(CourseRun.start_date)
        .all()
    )
    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "messages": messages,
        "csrf_token": csrf_token,
        "instructor_runs": instructor_runs,
    }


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
                "Failed Tests",
                "Total Tests",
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
                    p.failed_tests,
                    p.total_tests,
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


# ---- Student detail ----

@router.get("/{slug}/instructor/participants/{user_id}/", response_class=HTMLResponse)
def participant_detail(
    slug: str,
    user_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read-only detail page for one student, across their whole history in
    the course: headline statistics, their course runs, unit progress and
    full test history. It changes nothing.
    """
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.user_id == user_id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not course_user or course_user.user.is_staff:
        raise HTTPException(status_code=404, detail="Participant not found")

    user = course_user.user
    calc = ProgressCalculator(db, ctx.course)
    info = calc.get_participant_figures(user)

    # Course runs the student is enrolled in (Demo runs never contribute to
    # a participant's figures anywhere in Pacer), with the student's
    # sequence in each.
    run_enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == user.id,
            CourseRun.course_id == ctx.course.id,
            CourseRun.status != "demo",
        )
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )

    # Unit progress: finished units (with their finish date) and units the
    # student started but has not finished. Units never started are not
    # listed.
    unit_progress = (
        db.query(UnitProgress)
        .join(UnitProgress.unit)
        .filter(
            UnitProgress.user_id == user.id,
            Unit.course_id == ctx.course.id,
            UnitProgress.started_at.isnot(None),
        )
        .order_by(Unit.running_number)
        .all()
    )
    finished_units = [up for up in unit_progress if up.finished_at is not None]
    in_progress_units = [up for up in unit_progress if up.finished_at is None]

    # Full test history: one entry per registration, with its recorded
    # result when one exists. Demo-run registrations are excluded, matching
    # the figures above.
    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.user_id == user.id)
        .join(TestRegistration.test)
        .filter(Test.course_id == ctx.course.id)
        .join(TestRegistration.test_date)
        .join(TestDate.course_run)
        .filter(CourseRun.status != "demo")
        .options(
            selectinload(TestRegistration.test),
            selectinload(TestRegistration.test_date),
            selectinload(TestRegistration.result),
        )
        .order_by(Test.running_number, TestDate.scheduled_at)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "student": user,
            "info": info,
            "run_enrollments": run_enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "registrations": registrations,
        }
    )
    return _templates().TemplateResponse(request, "courses/participant_detail.html", base)


# ---- Course runs ----

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
VALID_STATUSES = {"active", "completed", "demo"}
STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]


def _instructor_candidates(
    db: Session, course_id: int, current_instructor_id: int | None = None
) -> list[User]:
    """Every staff user of the application together with every instructor of the course."""
    candidates: dict[int, User] = {}
    for user in db.query(User).filter(User.is_staff == True).all():  # noqa: E712
        candidates[user.id] = user
    course_instructors = (
        db.query(CourseUser)
        .filter(CourseUser.course_id == course_id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    for cu in course_instructors:
        candidates[cu.user_id] = cu.user
    # The run's currently assigned instructor is always among the options.
    if current_instructor_id is not None and current_instructor_id not in candidates:
        assigned = db.get(User, current_instructor_id)
        if assigned:
            candidates[assigned.id] = assigned
    return sorted(candidates.values(), key=lambda u: u.username)


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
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
        .filter(CourseRun.course_id == ctx.course.id)
        .options(
            selectinload(CourseRun.test_dates),
            selectinload(CourseRun.enrollments).selectinload(CourseRunEnrollment.user),
            selectinload(CourseRun.instructor),
        )
    )
    if status in VALID_STATUSES:
        query = query.filter(CourseRun.status == status)
    if scope == "mine":
        query = query.filter(CourseRun.instructor_id == current_user.id)
    course_runs = (
        query.order_by(
            CourseRun.semester.is_(None),
            CourseRun.semester.desc(),
            CourseRun.study_program.asc(),
            CourseRun.course_level.asc(),
        )
        .all()
    )
    # Enrolled totals exclude staff-role users and Demo-run enrollments, so
    # neither contributes to any count shown on the course-run list.
    enrolled_counts: dict[int, int] = {}
    for run in course_runs:
        if run.status == "demo":
            enrolled_counts[run.id] = 0
        else:
            enrolled_counts[run.id] = sum(1 for e in run.enrollments if not e.user.is_staff)
    base.update(
        {
            "course_runs": course_runs,
            "enrolled_counts": enrolled_counts,
            "status_filter": status if status in VALID_STATUSES else "all",
            "scope": scope if scope in ("mine", "all") else "all",
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


def _default_run_form() -> dict:
    return {
        "title": "",
        "semester": "",
        "study_program": "",
        "course_level": "",
        "instructor": "",
        "status": "active",
        "start_date": "",
        "end_date": "",
        "weeks": 12,
        "excluded_weeks": [],
        "test_date_count": 6,
    }


def _edit_run_form(course_run: CourseRun) -> tuple[dict, range]:
    try:
        excluded = json.loads(course_run.excluded_weeks)
        if not isinstance(excluded, list):
            excluded = []
        excluded = [int(w) for w in excluded]
    except (json.JSONDecodeError, TypeError, ValueError):
        excluded = []
    form = {
        "title": course_run.title,
        "semester": course_run.semester or "",
        "study_program": course_run.study_program or "",
        "course_level": course_run.course_level or "",
        "instructor": str(course_run.instructor_id) if course_run.instructor_id else "",
        "status": course_run.status,
        "start_date": course_run.start_date.isoformat(),
        "end_date": course_run.end_date.isoformat(),
        "weeks": course_run.weeks,
        "excluded_weeks": excluded,
        "test_date_count": course_run.test_date_count,
    }
    return form, range(1, max(12, course_run.weeks) + 1)


def _render_course_run_form(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    *,
    heading: str,
    form: dict,
    instructor_id: int | None = None,
    excluded_week_range: range,
) -> HTMLResponse:
    """Render the create/edit course-run form for the current user's permission level.

    Non-managers see the page's title and the reason the form is absent;
    instructors of the course and staff users see the full form.
    """
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    candidates = _instructor_candidates(db, ctx.course.id, instructor_id)
    base.update(
        {
            "heading": heading,
            "form": form,
            "instructor_candidates": candidates,
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "excluded_week_range": excluded_week_range,
            "can_manage": can_manage_enrollments(ctx, current_user),
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_create_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not can_manage_enrollments(ctx, current_user) and not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")
    return _render_course_run_form(
        request,
        response,
        ctx,
        current_user,
        db,
        heading="Create course run",
        form=_default_run_form(),
        excluded_week_range=range(1, 13),
    )


@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_create_post(
    slug: str,
    request: Request,
    response: Response,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(default=""),
    end_date: str = Form(default=""),
    weeks: int = Form(default=12),
    excluded_weeks: list[int] = Form(default=[]),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # A participant who reaches the page sees it but has no control; any
    # attempt to create a run is refused with the same message.
    if not can_manage_enrollments(ctx, current_user):
        return _render_course_run_form(
            request,
            response,
            ctx,
            current_user,
            db,
            heading="Create course run",
            form=_default_run_form(),
            excluded_week_range=range(1, 13),
        )

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    semester = semester.strip()
    if status not in VALID_STATUSES:
        status = "active"
    if status != "demo" and semester and not SEMESTER_RE.fullmatch(semester):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302
        )
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302
        )
        add_flash(redirect, request, "Invalid start or end date.", "error")
        return redirect

    course_run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=semester or None,
        study_program=study_program or None,
        course_level=course_level or None,
        instructor_id=int(instructor) if instructor else None,
        status=status,
        start_date=start,
        end_date=end,
        weeks=weeks,
        excluded_weeks=json.dumps(list(excluded_weeks)),
        test_date_count=test_date_count,
    )
    db.add(course_run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if not can_manage_enrollments(ctx, current_user) and not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")

    form, excluded_week_range = _edit_run_form(course_run)
    return _render_course_run_form(
        request,
        response,
        ctx,
        current_user,
        db,
        heading="Edit course run",
        form=form,
        instructor_id=course_run.instructor_id,
        excluded_week_range=excluded_week_range,
    )


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(default=""),
    end_date: str = Form(default=""),
    weeks: int = Form(default=12),
    excluded_weeks: list[int] = Form(default=[]),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # A participant who reaches the page sees it but has no control; any
    # attempt to edit a run is refused with the same message.
    if not can_manage_enrollments(ctx, current_user):
        form, excluded_week_range = _edit_run_form(course_run)
        return _render_course_run_form(
            request,
            response,
            ctx,
            current_user,
            db,
            heading="Edit course run",
            form=form,
            instructor_id=course_run.instructor_id,
            excluded_week_range=excluded_week_range,
        )

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    semester = semester.strip()
    if status not in VALID_STATUSES:
        status = "active"
    if status != "demo" and semester and not SEMESTER_RE.fullmatch(semester):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Invalid start or end date.", "error")
        return redirect

    course_run.title = title
    course_run.semester = semester or None
    course_run.study_program = study_program or None
    course_run.course_level = course_level or None
    course_run.instructor_id = int(instructor) if instructor else None
    course_run.status = status
    course_run.start_date = start
    course_run.end_date = end
    course_run.weeks = weeks
    course_run.excluded_weeks = json.dumps(list(excluded_weeks))
    course_run.test_date_count = test_date_count
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates_get(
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
        .filter(TestDate.course_run_id == course_run_id)
        .options(selectinload(TestDate.test), selectinload(TestDate.registrations))
        .order_by(TestDate.scheduled_at)
        .all()
    )

    base.update(
        {
            "course_run": course_run,
            "test_dates": test_dates,
            "tests": ctx.course.tests,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_test_dates.html", base)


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
    participants = calc.get_run_overview(course_run)
    next_test_summary = calc.get_next_test_summary(participants)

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
                    p.email,
                    p.pace,
                    p.completed_units,
                    p.total_units,
                    p.passed_tests,
                    p.total_tests,
                    p.total_failed_sittings,
                    p.open_failures if p.open_failures is not None else "",
                    p.days_since_last_attended if p.days_since_last_attended is not None else "",
                    "Yes" if p.registered_ahead else "No",
                    p.status.label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename={slug}-courserun-{course_run_id}-overview.csv"
            },
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": next_test_summary,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


def _course_run_enrollments_data(
    db: Session,
    ctx: CourseContext,
    course_run: CourseRun,
) -> tuple[list[CourseRunEnrollment], list[CourseUser], dict[int, list[CourseRun]]]:
    """Build the (enrollments, available_participants, move_candidates) context."""
    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run.id)
        .options(selectinload(CourseRunEnrollment.user))
        .order_by(CourseRunEnrollment.enrolled_at)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}
    available_query = db.query(CourseUser).filter(
        CourseUser.course_id == ctx.course.id,
        CourseUser.is_participant == True,  # noqa: E712
    )
    if enrolled_user_ids:
        available_query = available_query.filter(~CourseUser.user_id.in_(enrolled_user_ids))
    available_participants = available_query.order_by(CourseUser.granted_at).all()

    # Move-to-another-run candidates: the course's runs this participant is
    # not already enrolled in (never the run they are being moved from, never
    # a run they already hold).
    user_ids = [e.user_id for e in enrollments]
    course_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.start_date)
        .all()
    )
    held_run_ids_by_user: dict[int, set[int]] = {uid: set() for uid in user_ids}
    if user_ids:
        user_enrollments = (
            db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id.in_(user_ids),
                CourseRun.course_id == ctx.course.id,
            )
            .all()
        )
        for ue in user_enrollments:
            held_run_ids_by_user.setdefault(ue.user_id, set()).add(ue.course_run_id)
    move_candidates: dict[int, list[CourseRun]] = {}
    for e in enrollments:
        held = held_run_ids_by_user.get(e.user_id, set())
        move_candidates[e.id] = [r for r in course_runs if r.id not in held]

    return enrollments, available_participants, move_candidates


def _render_enrollments_page(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    course_run: CourseRun,
) -> HTMLResponse:
    """Render the run's enrollments page for the current user's permission level.

    Non-managers see the roster and the reason their controls are absent;
    instructors of the course and staff users see the full set of controls.
    """
    enrollments, available_participants, move_candidates = _course_run_enrollments_data(
        db, ctx, course_run
    )
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available_participants,
            "move_candidates": move_candidates,
            "can_manage": can_manage_enrollments(ctx, current_user),
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Everyone who can reach the page sees it; only managers get the controls.
    if not can_manage_enrollments(ctx, current_user) and not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")

    return _render_enrollments_page(request, response, ctx, current_user, db, course_run)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def course_run_enroll_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    course_user_id: int | None = Form(default=None),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # A participant who reaches the page sees it but has no control; any
    # attempt to change an enrollment is refused with the same message.
    if not can_manage_enrollments(ctx, current_user):
        return _render_enrollments_page(request, response, ctx, current_user, db, course_run)

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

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
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=303,
    )
    if existing:
        add_flash(redirect, request, "Already enrolled in this course run.", "warning")
        return redirect

    # Sequence: this participant's enrollment chain within the course.
    existing_count = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRun.course_id == ctx.course.id,
        )
        .count()
    )
    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=existing_count + 1,
    )
    db.add(enrollment)
    db.commit()

    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move/")
async def course_run_enroll_move(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    response: Response,
    target_run_id: int | None = Form(default=None),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    # A participant who reaches the page sees it but has no control; any
    # attempt to change an enrollment is refused with the same message.
    if not can_manage_enrollments(ctx, current_user):
        return _render_enrollments_page(request, response, ctx, current_user, db, course_run)

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    target_run = db.get(CourseRun, target_run_id)
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=303,
    )
    if not target_run or target_run.course_id != ctx.course.id:
        add_flash(redirect, request, "Target course run not found.", "error")
        return redirect
    if target_run.id == course_run_id:
        add_flash(redirect, request, "Cannot move a participant to the run they are already in.", "warning")
        return redirect

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == enrollment.user_id,
            CourseRunEnrollment.course_run_id == target_run.id,
        )
        .first()
    )
    if existing:
        add_flash(redirect, request, "Already enrolled in this course run.", "warning")
        return redirect

    username = enrollment.user.username
    target_title = target_run.title
    enrollment.course_run_id = target_run.id
    db.commit()

    add_flash(redirect, request, f"Moved {username} to {target_title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove/")
async def course_run_enroll_remove(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    response: Response,
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    # A participant who reaches the page sees it but has no control; any
    # attempt to change an enrollment is refused with the same message.
    if not can_manage_enrollments(ctx, current_user):
        return _render_enrollments_page(request, response, ctx, current_user, db, course_run)

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    username = enrollment.user.username
    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=303,
    )
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/")
async def course_run_test_dates_post(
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
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=302
        )
        add_flash(redirect, request, "Invalid date/time format.", "error")
        return redirect

    skip_dates: set[str] = set()
    for sd in [skip_date_1, skip_date_2, skip_date_3]:
        if sd.strip():
            skip_dates.add(sd.strip())

    if remove_existing:
        existing = db.query(TestDate).filter(TestDate.course_run_id == course_run_id).all()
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
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                reg.result.percentage if reg.result and reg.result.percentage is not None else "",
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

def _next_not_yet_passed_test(db: Session, course: Course, user_id: int) -> Test | None:
    """The lowest-numbered test of the course the participant has not yet passed.

    A test counts as passed only when the participant has a result recorded with
    attendance and a recorded pass. A test that was failed, missed, or is merely
    registered-for or ungraded does not count as passed, so it can still be the
    next not-yet-passed test.
    """
    passed_test_ids = {
        row[0]
        for row in db.query(Test.id)
        .join(TestRegistration, TestRegistration.test_id == Test.id)
        .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
        .filter(
            Test.course_id == course.id,
            TestRegistration.user_id == user_id,
            TestResult.attended == True,  # noqa: E712
            TestResult.passed == True,  # noqa: E712
        )
        .all()
    }
    for test in course.tests:  # already ordered by running_number
        if test.id not in passed_test_ids:
            return test
    return None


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
        .filter(TestRegistration.test_date_id == test_date_id)
        .options(
            selectinload(TestRegistration.user),
            selectinload(TestRegistration.test),
            selectinload(TestRegistration.result),
        )
        .order_by(TestRegistration.registered_at)
        .all()
    )

    # Participants of the course, for the add-a-walk-in control.
    participants = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .options(selectinload(CourseUser.user))
        .order_by(CourseUser.granted_at)
        .all()
    )

    # Next not-yet-passed test per participant: the default offered by the
    # add control and by every row's change-test control.
    next_test_by_user: dict[int, Test | None] = {}
    for cu in participants:
        next_test_by_user[cu.user_id] = _next_not_yet_passed_test(db, ctx.course, cu.user_id)
    for reg in registrations:
        if reg.user_id not in next_test_by_user:
            next_test_by_user[reg.user_id] = _next_not_yet_passed_test(db, ctx.course, reg.user_id)
    default_next_test = next_test_by_user.get(participants[0].user_id) if participants else None

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "tests": ctx.course.tests,
            "participants": participants,
            "next_test_by_user": next_test_by_user,
            "default_next_test": default_next_test,
        }
    )
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


@router.post("/{slug}/instructor/test-dates/{test_date_id}/add-registration/")
async def test_date_add_registration(
    slug: str,
    test_date_id: int,
    request: Request,
    participant_id: str = Form(default=""),
    test_id: str = Form(default=""),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    try:
        participant_user_id = int(participant_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=404)
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.user_id == participant_user_id,
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=303
    )

    # No test chosen: default to the participant's next not-yet-passed test.
    # If the participant has none, a test must be chosen explicitly.
    test: Test | None = None
    try:
        chosen_test_id = int(test_id)
    except (TypeError, ValueError):
        chosen_test_id = None
    if chosen_test_id is not None:
        test = db.get(Test, chosen_test_id)
        if not test or test.course_id != ctx.course.id:
            raise HTTPException(status_code=404)
    else:
        test = _next_not_yet_passed_test(db, ctx.course, course_user.user_id)
        if not test:
            add_flash(redirect, request, "Choose a test for the participant.", "warning")
            return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == course_user.user_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date.id,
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

    registration = TestRegistration(
        user_id=course_user.user_id,
        test_id=test.id,
        test_date_id=test_date.id,
    )
    db.add(registration)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "TEST_REGISTER", "test_date", test_date.id)

    add_flash(redirect, request, f"Registered {course_user.user.username} for {test.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/registrations/{registration_id}/change-test/")
async def test_registration_change_test(
    slug: str,
    test_date_id: int,
    registration_id: int,
    request: Request,
    test_id: str = Form(default=""),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    registration = db.get(TestRegistration, registration_id)
    if (
        not registration
        or registration.test_date_id != test_date_id
        or registration.test_date.course_run.course_id != ctx.course.id
    ):
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=303
    )

    # No test chosen: default to the participant's next not-yet-passed test.
    # If the participant has none, a test must be chosen explicitly.
    test: Test | None = None
    try:
        chosen_test_id = int(test_id)
    except (TypeError, ValueError):
        chosen_test_id = None
    if chosen_test_id is not None:
        test = db.get(Test, chosen_test_id)
        if not test or test.course_id != ctx.course.id:
            raise HTTPException(status_code=404)
    else:
        test = _next_not_yet_passed_test(db, ctx.course, registration.user_id)
        if not test:
            add_flash(redirect, request, "Choose a test for the registration.", "warning")
            return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == registration.user_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
            TestRegistration.id != registration.id,
        )
        .first()
    )
    if existing:
        add_flash(
            redirect,
            request,
            f"{registration.user.username} is already registered for {test.title} on this date.",
            "warning",
        )
        return redirect

    username = registration.user.username
    test_title = test.title
    registration.test_id = test.id
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "TEST_CHANGE", "test_registration", registration.id)

    add_flash(redirect, request, f"Moved {username} to {test_title}.", "success")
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

    # Validate every percentage before storing anything, so an invalid entry
    # leaves the existing results untouched.
    percentages: dict[int, float | None] = {}
    for reg in registrations:
        raw = str(form.get(f"percentage_{reg.id}", "")).strip()
        if not raw:
            percentages[reg.id] = None
            continue
        try:
            value = float(raw)
        except ValueError:
            value = None
        if value is None or value < 0 or value > 100:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
                status_code=302,
            )
            add_flash(
                redirect,
                request,
                f"Percentage must be a number between 0 and 100 — \"{raw}\" was not saved.",
                "error",
            )
            return redirect
        percentages[reg.id] = value

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        percentage = percentages[reg.id]

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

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
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect
