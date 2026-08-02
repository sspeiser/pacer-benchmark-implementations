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
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, has_enrollment_permission, get_course_context, get_current_user, require_instructor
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
from sqlalchemy import func
from sqlalchemy.orm import selectinload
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

    # Active runs where this user is the assigned instructor (for sidebar).
    active_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.status == "active",
            CourseRun.instructor_id == current_user.id,
        )
        .all()
    )

    is_allowed = has_enrollment_permission(current_user, db)

    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "messages": messages,
        "csrf_token": csrf_token,
        "active_runs_instructor": active_runs,
        "is_allowed": is_allowed,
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
            ["Name", "Email", "Pace", "Completed Units", "Total Units", "Passed Tests", "Total Tests", "Status"]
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

# ---- Course runs list ----

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


def _get_instructor_candidates(db: Session, ctx: CourseContext) -> list[User]:
    """Return every staff user union course instructors."""
    # Staff users (active only)
    staff = (
        db.query(User)
        .filter(User.is_staff == True, User.is_active == True)  # noqa: E712
        .all()
    )
    # Course instructors
    course_instructors = (
        db.query(User)
        .join(CourseUser, User.id == CourseUser.user_id)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_instructor == True,  # noqa: E712
        )
        .distinct()
        .all()
    )
    # Union (deduplicate by id)
    seen = set()
    result: list[User] = []
    for u in staff + course_instructors:
        if u.id not in seen:
            seen.add(u.id)
            result.append(u)
    return result


def _build_courserun_list_ctx(
    db: Session, ctx: CourseContext, status_filter: str = "all", scope_filter: str = "all", current_user: User | None = None
) -> dict:
    """Query and sort course runs according to the spec."""

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    if status_filter != "all":
        query = query.filter(CourseRun.status == status_filter)

    # Scope filter — "My runs" narrows by assigned instructor
    if scope_filter == "my" and current_user:
        query = query.filter(CourseRun.instructor_id == current_user.id)

    runs = query.all()

    # Sort: semester DESC (newer first), study_program ASC, course_level ASC; unset semester last
    def sort_key(run):
        sem = run.semester or ""
        sp = run.study_program or ""
        cl = run.course_level or ""
        has_sem = 0 if sem else 1  # 1 pushes to bottom (sorts after 0)

        if len(sem) >= 4 and sem[:4].isdigit():
            year = int(sem[:4])
            season = sem[5:] if len(sem) > 5 else ""
            # SS=1, WS=2 so -2 < -1 means WS sorts before SS in DESC order
            s_key = -2 if season == "WS" else (-1 if season == "SS" else 0)
            return (has_sem, -year, s_key, sp, cl)
        else:
            # For invalid/unknown semesters, sort by the full string reversed (DESC)
            negated = tuple(-ord(c) for c in sem)
            return (has_sem, 0, 0, sp, cl) + negated

    runs.sort(key=sort_key)

    # Enrolled counts per run — exclude Demo-run enrollments from Active/Completed figures.
    enrolled_counts: dict[int, int] = {}
    ids = [r.id for r in runs]
    if ids:
        rows = (
            db.query(CourseRunEnrollment.course_run_id, func.count(CourseRunEnrollment.id))
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.course_run_id.in_(ids),
                CourseRun.status != "demo",
            )
            .group_by(CourseRunEnrollment.course_run_id)
            .all()
        )
        enrolled_counts = {row[0]: row[1] for row in rows}

    return {
        "course_runs": runs,
        "enrolled_counts": enrolled_counts,
        "status_filter": status_filter,
        "scope_filter": scope_filter,
    }


@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    status_filter = request.query_params.get("status", "all")
    scope_filter = request.query_params.get("scope", "all")

    if status_filter not in ("all", "active", "completed", "demo"):
        status_filter = "all"
    if scope_filter not in ("all", "my"):
        scope_filter = "all"

    list_ctx = _build_courserun_list_ctx(db, ctx, status_filter, scope_filter, current_user)
    instructors = _get_instructor_candidates(db, ctx)

    base.update({**list_ctx, "instructors": instructors})
    return _templates().TemplateResponse(request, "courses/course_runs_list.html", base)


# ---- Create course run ----

@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_courserun_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructors = _get_instructor_candidates(db, ctx)
    base.update({"instructors": instructors})
    return _templates().TemplateResponse(request, "courses/create_courserun.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_courserun_post(
    slug: str,
    request: Request,
    response: Response,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    messages = get_and_clear_flash(request, response)

    # Parse start/end dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except ValueError:
        pass  # let form handle it
    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        pass

    # Validate semester format (except for Demo runs)
    if status != "demo" and semester and not SEMESTER_PATTERN.fullmatch(semester):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/new/", status_code=303)
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    # Parse instructor
    instructor_id: int | None = None
    if instructor.strip():
        try:
            instructor_id = int(instructor)
            if db.get(User, instructor_id) is None:
                instructor_id = None
        except ValueError:
            instructor_id = None

    # Build excluded_weeks as JSON array
    parsed_excluded: list[int] = []
    if excluded_weeks.strip():
        for part in excluded_weeks.split(","):
            part = part.strip()
            if part:
                try:
                    parsed_excluded.append(int(part))
                except ValueError:
                    pass

    run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=semester or None,
        study_program=study_program or None,
        course_level=course_level or None,
        instructor_id=instructor_id,
        status=status,
        start_date=sd,
        end_date=ed,
        weeks=max(weeks, 1),
        excluded_weeks=json.dumps(parsed_excluded),
        test_date_count=max(test_date_count, 0),
    )
    db.add(run)
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "COURSERUN_CREATE", "course_run", run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Edit course run ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_courserun_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    instructors = _get_instructor_candidates(db, ctx)

    try:
        excluded = json.loads(run.excluded_weeks)
        if not isinstance(excluded, list):
            excluded = []
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({
        "run": run,
        "instructors": instructors,
        "excluded_weeks": excluded,
    })
    return _templates().TemplateResponse(request, "courses/edit_courserun.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_courserun_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Parse start/end dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except ValueError:
        sd = run.start_date

    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        ed = run.end_date

    # Validate semester format (except for Demo runs)
    if status != "demo" and semester and not SEMESTER_PATTERN.fullmatch(semester):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=303)
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    # Parse instructor
    instructor_id: int | None = None
    if instructor.strip():
        try:
            instructor_id = int(instructor)
            if db.get(User, instructor_id) is None:
                instructor_id = None
        except ValueError:
            instructor_id = None

    # Build excluded_weeks as JSON array
    parsed_excluded: list[int] = []
    if excluded_weeks.strip():
        for part in excluded_weeks.split(","):
            part = part.strip()
            if part:
                try:
                    parsed_excluded.append(int(part))
                except ValueError:
                    pass

    run.title = title
    run.semester = semester or None
    run.study_program = study_program or None
    run.course_level = course_level or None
    run.instructor_id = instructor_id
    run.status = status
    run.start_date = sd
    run.end_date = ed
    run.weeks = max(weeks, 1)
    run.excluded_weeks = json.dumps(parsed_excluded)
    run.test_date_count = max(test_date_count, 0)

    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "COURSERUN_UPDATE", "course_run", run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def courserun_test_dates_page(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Course run test dates page (under the run's own address)."""
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    test_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    base.update({
        "course_run": run,
        "test_dates": test_dates,
        "tests": ctx.course.tests,
    })
    return _templates().TemplateResponse(request, "courses/course_run_testdates.html", base)


@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule", response_class=HTMLResponse)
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


# ---- Course-run overview ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview", response_class=HTMLResponse)
def run_overview(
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

    calc = ProgressCalculator(db, ctx.course)
    run_participants = calc.get_run_participants(course_run_id)

    base.update({
        "course_run": course_run,
        "run_participants": run_participants,
        "format": request.query_params.get("format", "html"),
    })
    return _templates().TemplateResponse(request, "courses/run_overview.html", base)


# ---- Course-run enrollments management ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def run_enrollments_manage(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    is_allowed = base["is_allowed"]

    # Enrolled enrollments with user + course info (for move targets).
    enrolled_enrs = [e for e in course_run.enrollments]
    enrolled_user_ids = {e.user_id for e in enrolled_enrs}

    # All other runs of this course (for move target options).
    all_other_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id, CourseRun.id != course_run_id)
        .order_by(CourseRun.start_date)
        .all()
    )

    # Course participants not yet enrolled in this run.
    available = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    available_participants = [cu for cu in available if cu.user_id not in enrolled_user_ids]

    # Compute move targets per user: runs of this course the user is NOT enrolled in.
    move_targets_by_user: dict[int, list[CourseRun]] = {}
    for enr in enrolled_enrs:
        uid = enr.user_id
        # Check ALL enrollments across the course.
        all_user_enrs = (
            db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == uid,
                CourseRun.course_id == ctx.course.id,
            )
            .all()
        )
        enrolled_run_ids = {e.course_run_id for e in all_user_enrs}
        targets = [r for r in all_other_runs if r.id not in enrolled_run_ids and r.id != course_run_id]
        move_targets_by_user[uid] = targets

    base.update({
        "course_run": course_run,
        "enrolled_enrs": enrolled_enrs,
        "all_other_runs": all_other_runs,
        "move_targets_by_user": move_targets_by_user,
        "available_participants": available_participants,
    })

    if not is_allowed:
        base["messages"] = [{"type": "warning", "message": "Only instructors can change enrollments."}]

    return _templates().TemplateResponse(request, "courses/run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def run_enrollments_action(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    course_user_id: int = Form(default=0),
    remove_user_id: int = Form(default=0),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if not has_enrollment_permission(current_user, db):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "warning")
        return redirect

    # Remove action
    if remove_user_id > 0:
        enr = (
            db.query(CourseRunEnrollment)
            .filter(
                CourseRunEnrollment.course_run_id == course_run_id,
                CourseRunEnrollment.user_id == remove_user_id,
            )
            .first()
        )
        if enr:
            participant = enr.user
            title = course_run.title
            db.delete(enr)
            db.commit()

            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
                status_code=303,
            )
            add_flash(redirect, request, f"Removed {participant.username} from {title}.", "success")
            return redirect

    # Enroll action (must have course_user_id > 0)
    if course_user_id > 0:
        cu = db.get(CourseUser, course_user_id)
        if not cu or cu.course_id != ctx.course.id:
            raise HTTPException(status_code=404)

        # Check not already enrolled
        existing = (
            db.query(CourseRunEnrollment)
            .filter(
                CourseRunEnrollment.user_id == cu.user_id,
                CourseRunEnrollment.course_run_id == course_run_id,
            )
            .first()
        )
        if existing:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
                status_code=303,
            )
            add_flash(redirect, request, f"{cu.user.username} is already enrolled in this run.", "warning")
            return redirect

        enrollment = CourseRunEnrollment(
            user_id=cu.user_id,
            course_run_id=course_run_id,
        )
        db.add(enrollment)
        db.commit()

        title = course_run.title
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, f"Enrolled {cu.user.username} in {title}.", "success")
        return redirect

    # No action specified — just show the page (redirect to GET)
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=303,
    )


# ---- Move participant to another run ----

@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/move")
async def move_enrollment(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    target_run_id: int = Form(...),
    remove_user_id: int = Form(default=0),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not has_enrollment_permission(current_user, db):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "warning")
        return redirect

    src_run = db.get(CourseRun, course_run_id)
    dst_run = db.get(CourseRun, target_run_id)
    if not src_run or not dst_run or src_run.course_id != ctx.course.id or dst_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if src_run.id == dst_run.id:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, "Cannot move to the same run.", "warning")
        return redirect

    # Find current enrollment
    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == course_run_id,
            CourseRunEnrollment.user_id == remove_user_id,
        )
        .first()
    )
    if not enrollment:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, "Enrollment not found.", "error")
        return redirect

    # Check not already enrolled in target (shouldn't happen with filter, but guard anyway)
    dup = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == target_run_id,
            CourseRunEnrollment.user_id == remove_user_id,
        )
        .first()
    )
    if dup:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, f"{enrollment.user.username} is already enrolled in {dst_run.title}.", "warning")
        return redirect

    # Add enrollment to the new run (participant keeps all their existing enrollments)
    new_enrollment = CourseRunEnrollment(
        user_id=enrollment.user_id,
        course_run_id=target_run_id,
    )
    db.add(new_enrollment)
    db.commit()

    participant = enrollment.user
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=303,
    )
    add_flash(redirect, request, f"Moved {participant.username} to {dst_run.title}.", "success")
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
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/", status_code=302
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

def _next_not_yet_passed_test(
    db: Session, course: Course, user_id: int,
) -> Test | None:
    """Return the lowest-running-number test for which the participant has no passing result."""
    for test in course.tests:
        exists = (
            db.query(TestResult.id)
            .join(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test.id,
                TestResult.attended.is_(True),
                TestResult.passed.is_(True),
            )
            .limit(1)
            .first()
        )
        if not exists:
            return test
    return None


def _all_tests_passed(
    db: Session, course: Course, user_id: int,
) -> bool:
    """Return True when the participant has a passing result for every test."""
    for test in course.tests:
        exists = (
            db.query(TestResult.id)
            .join(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test.id,
                TestResult.attended.is_(True),
                TestResult.passed.is_(True),
            )
            .limit(1)
            .first()
        )
        if not exists:
            return False
    return len(list(course.tests)) > 0


def _course_participants(
    db: Session, course_id: int,
) -> list[CourseUser]:
    """Return participants of a course ordered by enrollment date."""
    return (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == course_id,
            CourseUser.is_participant.is_(True),
        )
        .order_by(CourseUser.granted_at)
        .all()
    )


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
            selectinload(TestRegistration.test),
            selectinload(TestRegistration.test_date).selectinload(TestDate.course_run),
        )
        .order_by(TestRegistration.registered_at)
        .all()
    )

    all_tests = list(ctx.course.tests)
    participants = _course_participants(db, ctx.course.id)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "test_date": test_date,
        "registrations": registrations,
        "all_tests": all_tests,
        "participants": participants,
    })
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


# ---- Add walk-in (POST) ----

@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/walkin/")
async def test_results_walkin(
    slug: str,
    test_date_id: int,
    request: Request,
    response: Response,
    participant_id: int = Form(...),
    test_id: int = Form(default=0),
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

    participant = db.get(User, participant_id)
    if not participant:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
        )
        add_flash(redirect, request, "Participant not found.", "error")
        return redirect

    # Resolve test: use default (next not-yet-passed) or explicit choice
    if test_id > 0:
        target_test = db.get(Test, test_id)
        if not target_test or target_test.course_id != ctx.course.id:
            target_test = _next_not_yet_passed_test(db, ctx.course, participant_id)
    else:
        target_test = _next_not_yet_passed_test(db, ctx.course, participant_id)

    if target_test is None:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
        )
        add_flash(redirect, request, "All tests passed — cannot select a default test.", "warning")
        return redirect

    # Check for duplicate registration
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == participant_id,
            TestRegistration.test_id == target_test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
        )
        add_flash(redirect, request, f"{participant.username} is already registered for {target_test.title} on this date.", "warning")
        return redirect

    # Create registration (walk-in)
    reg = TestRegistration(
        user_id=participant_id,
        test_id=target_test.id,
        test_date_id=test_date_id,
    )
    db.add(reg)
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "WALKIN_ADD", "test_registration", reg.id)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
    )
    add_flash(redirect, request, f"{participant.username} registered for {target_test.title}.", "success")
    return redirect


# ---- Change registration test (POST) ----

@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/change-test/")
async def test_results_change_test(
    slug: str,
    test_date_id: int,
    request: Request,
    response: Response,
    registration_id: int = Form(...),
    change_test_id: int = Form(default=0),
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

    reg = db.get(TestRegistration, registration_id)
    if not reg or reg.test_date_id != test_date_id:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
        )
        add_flash(redirect, request, "Registration not found.", "error")
        return redirect

    # Resolve target test.  When the user picked nothing (Default / unchanged) use
    # their next-not-yet-passed test as the default.
    if change_test_id > 0:
        target_test = db.get(Test, change_test_id)
        if not target_test or target_test.course_id != ctx.course.id:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
            )
            add_flash(redirect, request, f"Test #{change_test_id} not found in this course.", "error")
            return redirect
    else:
        target_test = _next_not_yet_passed_test(db, ctx.course, reg.user_id)

    if target_test is None:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
        )
        add_flash(redirect, request, "No next not-yet-passed test for this participant.", "warning")
        return redirect

    old_test = reg.test
    if old_test.id == target_test.id:
        # Already on the right test — treat as success.
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
        )
        add_flash(redirect, request, f"Registration already for {target_test.title}.", "success")
        return redirect

    # Check for duplicate registration on the target test (another user already there)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == reg.user_id,
            TestRegistration.test_id == target_test.id,
            TestRegistration.test_date_id == test_date_id,
            TestRegistration.id != reg.id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
        )
        add_flash(redirect, request, f"{reg.user.username} is already registered for {target_test.title} on this date.", "warning")
        return redirect

    reg.test_id = target_test.id
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "TEST_CHANGE", "test_registration", reg.id)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302,
    )
    add_flash(redirect, request, f"Registration moved from {old_test.title} to {target_test.title}.", "success")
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
