from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_current_user, require_instructor
from app.models import (
    CourseAccessRequest,
    CourseRun,
    CourseUser,
    TestDate,
    TestRegistration,
    TestResult,
    User,
)
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
STATUS_CHOICES = [("active", "Active"), ("completed", "Completed"), ("demo", "Demo")]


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


# ---- Course runs list ----

def _get_instructor_candidates(db: Session, course_id: int) -> list[User]:
    """Get all staff users + course instructors as instructor candidates."""
    candidates = set()
    # Staff users
    for u in db.query(User).filter(User.is_staff == True):  # noqa: E712
        candidates.add(u.id)
    # Course instructors
    cu_records = (
        db.query(CourseUser)
        .filter(CourseUser.course_id == course_id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    for cu in cu_records:
        candidates.add(cu.user_id)
    # Also include any user who is currently assigned as instructor on a run of this course
    runs = db.query(CourseRun).filter(
        CourseRun.course_id == course_id,
        CourseRun.instructor_id.isnot(None),
    ).all()
    for r in runs:
        if r.instructor_id:
            candidates.add(r.instructor_id)
    return db.query(User).filter(User.id.in_(candidates)).order_by(User.username).all()


def _sort_course_runs(course_runs: list[CourseRun]) -> list[CourseRun]:
    """Sort by semester descending, study program ascending, course level ascending.
    Runs with no semester sort last."""
    # Separate runs with and without semester
    with_sem = [r for r in course_runs if r.semester is not None]
    without_sem = [r for r in course_runs if r.semester is None]

    # Stable sort: first by study_program asc, course_level asc, then by semester desc
    with_sem.sort(key=lambda r: (r.study_program or "", r.course_level or ""))
    with_sem.sort(key=lambda r: str(r.semester), reverse=True)

    return with_sem + without_sem


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def course_runs_list(
    slug: str,
    request: Request,
    response: Response,
    status_filter: str = Query(default="all"),
    scope: str = Query(default="all"),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Status filter
    if status_filter and status_filter != "all":
        query = query.filter(CourseRun.status == status_filter)

    # Scope filter: "my" means runs assigned to current user
    if scope == "my":
        query = query.filter(CourseRun.instructor_id == current_user.id)

    course_runs = query.all()
    course_runs = _sort_course_runs(course_runs)

    instructor_candidates = _get_instructor_candidates(db, ctx.course.id)

    base.update({
        "course_runs": course_runs,
        "status_filter": status_filter,
        "scope": scope,
        "instructor_candidates": instructor_candidates,
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "status_choices": STATUS_CHOICES,
    })
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---- Course run create ----

@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_create_get(
    slug: str,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "instructor_candidates": _get_instructor_candidates(db, ctx.course.id),
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "status_choices": STATUS_CHOICES,
    })
    return _templates().TemplateResponse(request, "courses/courserun_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_create_post(
    slug: str,
    request: Request,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_id: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks_raw: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    errors: list[str] = []

    # Validate semester format (unless status is demo)
    semester = semester.strip()
    if semester and status != "demo":
        if not SEMESTER_RE.match(semester):
            errors.append("Semester must look like 2026-WS or 2026-SS.")

    # Parse dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        errors.append("Invalid date format.")
        return _render_course_run_form_error(
            slug, request, errors, ctx.course.id, db, current_user, is_create=True
        )

    # Parse instructor_id
    inst_id: int | None = None
    if instructor_id.strip():
        try:
            inst_id = int(instructor_id)
        except ValueError:
            pass

    # Validate status
    valid_statuses = ["active", "completed", "demo"]
    if status not in valid_statuses:
        status = "active"

    # Parse excluded weeks
    try:
        excluded = json.loads(excluded_weeks_raw) if excluded_weeks_raw else []
    except (json.JSONDecodeError, TypeError):
        excluded = []

    if errors:
        return _render_course_run_form_error(
            slug, request, errors, ctx.course.id, db, current_user, is_create=True,
            title=title, semester=semester, study_program=study_program,
            course_level=course_level, instructor_id=instructor_id or "",
            status=status, start_date=start_date, end_date=end_date,
        )

    run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=semester if semester else None,
        study_program=study_program if study_program else None,
        course_level=course_level if course_level else None,
        instructor_id=inst_id,
        status=status,
        start_date=sd,
        end_date=ed,
        weeks=weeks,
        excluded_weeks=json.dumps(excluded),
        test_date_count=test_date_count,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course run edit ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def course_run_edit_get(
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

    candidates = _get_instructor_candidates(db, ctx.course.id)

    # Ensure the currently assigned instructor is in the list even if they no longer qualify
    if run.instructor_id and not any(c.id == run.instructor_id for c in candidates):
        current_inst = db.get(User, run.instructor_id)
        if current_inst:
            candidates.append(current_inst)

    try:
        excluded = json.loads(run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({
        "run": run,
        "instructor_candidates": candidates,
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "status_choices": STATUS_CHOICES,
        "excluded_weeks": excluded,
    })
    return _templates().TemplateResponse(request, "courses/courserun_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_id: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks_raw: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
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

    errors: list[str] = []

    # Validate semester format (unless status is demo)
    semester_val = semester.strip()
    if semester_val and status != "demo":
        if not SEMESTER_RE.match(semester_val):
            errors.append("Semester must look like 2026-WS or 2026-SS.")

    # Parse dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        errors.append("Invalid date format.")
        return _render_course_run_form_error(
            slug, request, errors, ctx.course.id, db, current_user, is_create=False,
            run=run, title=title, semester=semester_val, study_program=study_program,
            course_level=course_level, instructor_id=instructor_id or "",
            status=status, start_date=start_date, end_date=end_date,
        )

    # Parse instructor_id
    inst_id: int | None = None
    if instructor_id.strip():
        try:
            inst_id = int(instructor_id)
        except ValueError:
            pass

    # Validate status
    valid_statuses = ["active", "completed", "demo"]
    if status not in valid_statuses:
        status = "active"

    # Parse excluded weeks
    try:
        excluded = json.loads(excluded_weeks_raw) if excluded_weeks_raw else []
    except (json.JSONDecodeError, TypeError):
        excluded = []

    if errors:
        return _render_course_run_form_error(
            slug, request, errors, ctx.course.id, db, current_user, is_create=False,
            run=run, title=title, semester=semester_val, study_program=study_program,
            course_level=course_level, instructor_id=instructor_id or "",
            status=status, start_date=start_date, end_date=end_date,
        )

    run.title = title
    run.semester = semester_val if semester_val else None
    run.study_program = study_program if study_program else None
    run.course_level = course_level if course_level else None
    run.instructor_id = inst_id
    run.status = status
    run.start_date = sd
    run.end_date = ed
    run.weeks = weeks
    run.excluded_weeks = json.dumps(excluded)
    run.test_date_count = test_date_count

    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


def _render_course_run_form_error(
    slug: str,
    request: Request,
    errors: list[str],
    course_id: int,
    db: Session,
    current_user: User,
    *,
    is_create: bool = True,
    run: CourseRun | None = None,
    **form_values: object,
) -> RedirectResponse:
    """Redirect back to form with error messages."""
    if is_create:
        redirect_url = f"/courses/{slug}/instructor/courseruns/new/"
    else:
        assert run is not None
        redirect_url = f"/courses/{slug}/instructor/courseruns/{run.id}/edit/"
    redirect = RedirectResponse(url=redirect_url, status_code=302)
    for err in errors:
        add_flash(redirect, request, err, "error")
    return redirect


# ---- Course run schedule (at run's address) ----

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


# ---- Course run test dates page (at run's address) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_testdates(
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

    base.update({
        "course_run": course_run,
        "existing_dates": existing_dates,
        "tests": tests,
    })
    return _templates().TemplateResponse(request, "courses/courserun_testdates.html", base)


# ---- Test date generation (at run's address) ----

@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/")
async def course_run_create_testdates(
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
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates", status_code=302
    )
    add_flash(redirect, request, f"Created {generated} test date(s).", "success")
    return redirect


# Keep old create-test-dates path working for backward compat
@router.get("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/", response_class=HTMLResponse)
def create_test_dates_get(
    slug: str,
    course_run_id: int,
    request: Request,
    ctx: CourseContext = Depends(require_instructor),
):
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates", status_code=302
    )


@router.post("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/")
async def create_test_dates_post_legacy(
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
    # Delegate to the new endpoint logic
    return await course_run_create_testdates(
        slug, course_run_id, request, first_date, first_time, interval,
        number_of_tests, remove_existing, skip_date_1, skip_date_2, skip_date_3,
        csrf_token, ctx, current_user, db,
    )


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
    writer.writerow(["Name", "Email", "Test", "Registered At", "Attended", "Score (%)", "Passed", "Notes"])
    for reg in registrations:
        result = reg.result
        score_value: float | str = ""
        if result and result.percentage is not None:
            score_value = result.percentage
        passed_value = ""
        if result and result.passed is True:
            passed_value = "Passed"
        elif result and result.passed is False:
            passed_value = "Failed"
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                "Yes" if (result and result.attended) else "No",
                score_value,
                passed_value,
                result.notes if result else "",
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

    # Check for validation error re-render data
    errors: dict[int, str] = {}
    submitted_values: dict[int, float] = {}
    try:
        error_data = json.loads(request.query_params.get("_errors", "{}"))
        if isinstance(error_data, dict) and error_data:
            # Convert string keys back to int
            errors = {int(k): v for k, v in error_data.get("errors", {}).items()}
            submitted_values = {int(k): float(v) for k, v in error_data.get("values", {}).items()}
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({"test_date": test_date, "registrations": registrations,
                 "errors": errors, "submitted_values": submitted_values})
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

    # Validate all percentage values first
    percentage_values: dict[int, float | None] = {}
    errors: dict[int, str] = {}

    for reg in registrations:
        percentage_key = f"percentage_{reg.id}"
        percentage_str = form.get(percentage_key, "")

        value: float | None = None
        if percentage_str:
            try:
                value = float(str(percentage_str))
            except ValueError:
                errors[reg.id] = "Enter a valid number"
                continue

            if value < 0 or value > 100:
                errors[reg.id] = "Score must be between 0 and 100"

        percentage_values[reg.id] = value

    # If validation errors, redirect back with submitted values for re-render
    if errors:
        error_payload = json.dumps({
            "errors": {str(k): v for k, v in errors.items()},
            "values": {str(k): v for k, v in percentage_values.items() if v is not None},
        })
        redirect_url = (
            f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"
            f"?_errors={error_payload}"
        )
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, "Please fix the errors above and try again.", "error")
        return redirect

    # All valid — save results
    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage = percentage_values.get(reg.id)
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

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
