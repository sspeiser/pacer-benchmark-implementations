from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_course_context, get_current_user, require_instructor, require_instructor_or_staff
import re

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

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
RUN_STATUSES = ["active", "completed", "demo"]


def _get_instructor_candidates(
    db: Session,
    course_id: int,
) -> list[User]:
    """Get every staff user plus every instructor of the course."""
    q = (
        db.query(User)
        .filter(
            or_(
                User.is_staff == True,  # noqa: E712
                User.id.in_(
                    db.query(CourseUser.user_id).filter(
                        CourseUser.course_id == course_id,
                        CourseUser.is_instructor == True,  # noqa: E712
                    )
                ),
            )
        )
        .distinct()
        .order_by(User.username)
    )
    return q.all()


@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
def course_run_list(
    slug: str,
    request: Request,
    response: Response,
    status_filter: str = "all",
    scope: str = "all_runs",
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # Build query
    q = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Status filter
    if status_filter and status_filter != "all":
        q = q.filter(CourseRun.status == status_filter)

    # Scope: My runs vs All runs
    if scope == "my_runs" and current_user.id:
        q = q.filter(CourseRun.instructor_id == current_user.id)

    # Sort: semester DESC (NULLs last), study_program ASC, course_level ASC
    stmt = q.order_by(
        text("semester IS NULL"),       # NULLs last
        text("COALESCE(semester, '') DESC"),  # semester descending
        text("study_program IS NULL"),   # NULLs last within same semester
        text("COALESCE(study_program, '') ASC"),
        text("course_level IS NULL"),    # NULLs last within same study program
        text("COALESCE(course_level, '') ASC"),
    )
    course_runs = stmt.all()

    base["course_runs"] = course_runs
    base["status_filter"] = status_filter
    base["scope"] = scope
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new", response_class=HTMLResponse)
def create_course_run_get(
    slug: str,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base["instructor_candidates"] = _get_instructor_candidates(db, ctx.course.id)
    base["study_programs"] = STUDY_PROGRAMS
    base["course_levels"] = COURSE_LEVELS
    base["run_statuses"] = RUN_STATUSES
    base["errors"] = {}
    return _templates().TemplateResponse(request, "courses/create_course_run.html", base)


@router.post("/{slug}/instructor/courseruns/new")
async def create_course_run_post(
    slug: str,
    request: Request,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_id: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Validation
    errors: dict[str, str] = {}

    if not title.strip():
        errors["title"] = "Title is required."

    # Semester validation: required for non-Demo runs
    if status != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    if status not in RUN_STATUSES:
        status = "active"

    # Parse dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        errors["start_date"] = "Invalid start date."

    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        errors["end_date"] = "Invalid end date."

    if not errors and "start_date" not in errors and "end_date" not in errors:
        if ed <= sd:
            errors["end_date"] = "End date must be after start date."

    # Instructor
    inst_id: int | None = None
    if instructor_id.strip():
        try:
            inst_id = int(instructor_id)
        except ValueError:
            pass

    if errors:
        base = _instructor_base_ctx(request, Response(), ctx, current_user, db)
        # Re-read flash to not lose existing messages
        from app.auth import get_and_clear_flash as _gacf
        _gacf(request, Response())
        base["messages"] = []
        base["instructor_candidates"] = _get_instructor_candidates(db, ctx.course.id)
        base["study_programs"] = STUDY_PROGRAMS
        base["course_levels"] = COURSE_LEVELS
        base["run_statuses"] = RUN_STATUSES
        base["errors"] = errors
        # Preserve form values
        base["form_values"] = {
            "title": title,
            "semester": semester if status == "demo" else semester.strip(),
            "study_program": study_program,
            "course_level": course_level,
            "instructor_id": instructor_id,
            "status": status,
            "start_date": start_date,
            "end_date": end_date,
            "weeks": weeks,
        }
        resp = _templates().TemplateResponse(request, "courses/create_course_run.html", base)
        # Add errors as flash-like inline alerts
        for err_msg in errors.values():
            add_flash(resp, request, err_msg, "error")
        return resp

    run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=semester.strip() if status == "demo" or SEMESTER_RE.match(semester.strip()) else None,
        study_program=study_program or None,
        course_level=course_level or None,
        instructor_id=inst_id,
        status=status,
        start_date=sd,
        end_date=ed,
        weeks=weeks,
        excluded_weeks=excluded_weeks,
        test_date_count=test_date_count,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns", status_code=302
    )
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit", response_class=HTMLResponse)
def edit_course_run_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    base["course_run"] = course_run
    base["instructor_candidates"] = _get_instructor_candidates(db, ctx.course.id)
    base["study_programs"] = STUDY_PROGRAMS
    base["course_levels"] = COURSE_LEVELS
    base["run_statuses"] = RUN_STATUSES
    base["errors"] = {}
    return _templates().TemplateResponse(request, "courses/edit_course_run.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit")
async def edit_course_run_post(
    slug: str,
    course_run_id: int,
    request: Request,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_id: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Validation
    errors: dict[str, str] = {}

    if not title.strip():
        errors["title"] = "Title is required."

    # Semester validation: required for non-Demo runs
    if status != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    if status not in RUN_STATUSES:
        status = "active"

    # Parse dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        errors["start_date"] = "Invalid start date."

    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        errors["end_date"] = "Invalid end date."

    if not errors and "start_date" not in errors and "end_date" not in errors:
        if ed <= sd:
            errors["end_date"] = "End date must be after start date."

    # Instructor
    inst_id: int | None = None
    if instructor_id.strip():
        try:
            inst_id = int(instructor_id)
        except ValueError:
            pass

    if errors:
        base = _instructor_base_ctx(request, Response(), ctx, current_user, db)
        from app.auth import get_and_clear_flash as _gacf
        _gacf(request, Response())
        base["messages"] = []
        base["course_run"] = course_run
        base["instructor_candidates"] = _get_instructor_candidates(db, ctx.course.id)
        base["study_programs"] = STUDY_PROGRAMS
        base["course_levels"] = COURSE_LEVELS
        base["run_statuses"] = RUN_STATUSES
        base["errors"] = errors
        base["form_values"] = {
            "title": title,
            "semester": semester if status == "demo" else semester.strip(),
            "study_program": study_program,
            "course_level": course_level,
            "instructor_id": instructor_id,
            "status": status,
            "start_date": start_date,
            "end_date": end_date,
            "weeks": weeks,
        }
        resp = _templates().TemplateResponse(request, "courses/edit_course_run.html", base)
        for err_msg in errors.values():
            add_flash(resp, request, err_msg, "error")
        return resp

    course_run.title = title.strip()
    if status == "demo":
        course_run.semester = semester.strip() or None
    else:
        course_run.semester = semester.strip() if SEMESTER_RE.match(semester.strip()) else None
    course_run.study_program = study_program or None
    course_run.course_level = course_level or None
    course_run.instructor_id = inst_id
    course_run.status = status
    course_run.start_date = sd
    course_run.end_date = ed
    course_run.weeks = weeks
    course_run.excluded_weeks = excluded_weeks
    course_run.test_date_count = test_date_count

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns", status_code=302
    )
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Course run schedule ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule", response_class=HTMLResponse)
def course_run_schedule_detail(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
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


# ---- Test dates page (list + generate) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates", response_class=HTMLResponse)
def run_testdates_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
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
    return _templates().TemplateResponse(request, "courses/run_testdates.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates")
async def run_testdates_post(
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
    ctx: CourseContext = Depends(require_instructor_or_staff),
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
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates", status_code=302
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
        while current_dt.strftime("%Y-%m-%d") in skip_dates:
            current_dt += timedelta(weeks=interval)

        if generated >= number_of_tests:
            break

        reg_deadline = datetime(current_dt.year, current_dt.month, current_dt.day, 0, 0, 0) - timedelta(seconds=1)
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
        url=f"/courses/{slug}/instructor/courseruns", status_code=302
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
    writer.writerow(["Name", "Email", "Test", "Registered At", "Score (%)"])
    for reg in registrations:
        score_value = ""
        if reg.result and reg.result.score is not None:
            score_value = str(reg.result.score)
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                score_value,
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
        .filter(TestRegistration.test_date_id == test_date_id)
        .order_by(TestRegistration.registered_at)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({"test_date": test_date, "registrations": registrations})
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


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

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        score_key = f"score_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        score_str = form.get(score_key, "")
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        score: float | None = None
        if score_str:
            try:
                score = float(str(score_str))
            except ValueError:
                redirect = RedirectResponse(
                    url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
                )
                add_flash(redirect, request, f"Invalid score for {reg.user.full_name}. Must be a number.", "error")
                return redirect

            if score < 0 or score > 100:
                redirect = RedirectResponse(
                    url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
                )
                add_flash(redirect, request, f"Score for {reg.user.full_name} must be between 0 and 100.", "error")
                return redirect

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        if reg.result:
            reg.result.attended = attended
            reg.result.score = score
            reg.result.passed = passed
            reg.result.notes = notes
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
        else:
            result = TestResult(
                test_registration_id=reg.id,
                attended=attended,
                score=score,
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
