from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_course_context, get_current_user, require_instructor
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
from app.services.progress import ProgressCalculator, UnitStatus, TestStatus

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
STATUSES = ["active", "completed", "demo"]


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
    # Get active runs where current user is the assigned instructor
    active_instructor_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.status == "active",
            CourseRun.instructor_id == current_user.id,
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
        "active_instructor_runs": active_instructor_runs,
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
    """Return every staff user plus every instructor of the course."""
    # Staff users
    staff_ids = {
        u.id for u in db.query(User).filter(User.is_staff == True)  # noqa: E712
    }
    # Course instructors (via course_users where is_instructor=True)
    instructor_ids = {
        cu.user_id for cu in db.query(CourseUser).filter(
            CourseUser.course_id == course_id,
            CourseUser.is_instructor == True,  # noqa: E712
        )
    }
    all_ids = staff_ids | instructor_ids
    return db.query(User).filter(User.id.in_(all_ids)).order_by(User.username).all()


def _sort_course_runs(course_runs: list[CourseRun]) -> list[CourseRun]:
    """Sort by semester desc (unset last), then study_program asc, course_level asc."""
    def sort_key(run: CourseRun) -> tuple:
        # Semester: if None, put at end; otherwise negate for descending
        sem = run.semester if run.semester else ""
        sem_priority = 1 if not sem else 0  # 0 sorts first (has semester), 1 sorts last (no semester)
        # For descending with semester present, use negative comparison (but strings don't negate well)
        # Instead: we reverse within the "has semester" group
        study_prog = run.study_program if run.study_program else ""
        clevel = run.course_level if run.course_level else ""
        return (sem_priority, sem, study_prog, clevel)

    def custom_sort_key(run: CourseRun) -> tuple:
        sem_priority = 0 if run.semester else 1
        # For descending semester sort, we negate by using a trick:
        # We want "2026-WS" > "2026-SS" > "2025-WS" etc in our sort order.
        # Since alpha sorting of semesters is already chronological ascending,
        # to get descending we invert within the "has semester" group.
        if run.semester:
            # Use ~trick: negate by returning inverse ordinal (but for strings, use reversed)
            # Simpler: return a key that puts newer semesters first
            try:
                year = int(run.semester[:4])
                half = 1 if run.semester.endswith("SS") else 2
            except (ValueError, IndexError):
                year = 9999
                half = 9
        else:
            year = -1  # unset goes last anyway via sem_priority
            half = -1
        return (sem_priority, -year, -half, run.study_program or "", run.course_level or "")

    return sorted(course_runs, key=custom_sort_key)


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status_filter: str = Query(default="all", alias="status"),
    scope: str = Query(default="all", alias="scope"),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Status filter
    if status_filter and status_filter.lower() not in ("", "all"):
        query = query.filter(CourseRun.status == status_filter.lower())

    # Scope filter: My runs vs All runs
    if scope == "my-runs":
        my_instructor_ids = {
            cu.user_id for cu in db.query(CourseUser).filter(
                CourseUser.course_id == ctx.course.id,
                CourseUser.is_instructor == True,  # noqa: E712
            )
        }
        my_instructor_ids.add(current_user.id) if current_user.is_staff else None

        if current_user.is_staff or current_user.id in my_instructor_ids:
            my_run_ids = {
                cr.id for cr in db.query(CourseRun).filter(
                    CourseRun.course_id == ctx.course.id,
                    CourseRun.instructor_id == current_user.id,
                )
            }
        else:
            my_run_ids = set()

        if my_run_ids:
            query = query.filter(CourseRun.id.in_(my_run_ids))
        else:
            query = query.filter(CourseRun.id == -1)  # return nothing

    course_runs = _sort_course_runs(query.all())

    # Gather instructor candidates for the page
    instructor_candidates = _get_instructor_candidates(db, ctx.course.id)

    base.update({
        "course_runs": course_runs,
        "instructor_candidates": instructor_candidates,
        "status_filter": status_filter,
        "scope": scope,
        "statuses": STATUSES,
    })
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---- Course run create (GET) ----

@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_create_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructor_candidates = _get_instructor_candidates(db, ctx.course.id)
    base.update({
        "instructor_candidates": instructor_candidates,
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "statuses": STATUSES,
        "errors": {},
    })
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


# ---- Course run create (POST) ----

@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_create_post(
    slug: str,
    request: Request,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: int = Form(default=0),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    errors: dict[str, str] = {}

    # Validate semester format (exempt for Demo)
    if status.lower() != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    # Validate dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except ValueError:
        errors["start_date"] = "Invalid start date."
        sd = None

    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        errors["end_date"] = "Invalid end date."
        ed = None

    if errors:
        # POST-Redirect-GET: redirect back to GET with flash messages for errors
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302
        )
        for msg in errors.values():
            add_flash(redirect, request, msg, "error")
        return redirect

    # Validate status
    if status.lower() not in STATUSES:
        status = "active"

    instructor_id = instructor if instructor > 0 else None

    run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=semester.strip() or None,
        study_program=study_program or None,
        course_level=course_level or None,
        instructor_id=instructor_id,
        status=status.lower(),
        start_date=sd,
        end_date=ed,
        weeks=weeks,
        excluded_weeks=excluded_weeks,
        test_date_count=test_date_count,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course run edit (GET) ----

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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    instructor_candidates = _get_instructor_candidates(db, ctx.course.id)
    # Ensure the run's current instructor is in the list
    if course_run.instructor_id:
        existing_ids = {u.id for u in instructor_candidates}
        if course_run.instructor_id not in existing_ids:
            inst = db.get(User, course_run.instructor_id)
            if inst and inst not in instructor_candidates:
                instructor_candidates.append(inst)

    base.update({
        "course_run": course_run,
        "instructor_candidates": instructor_candidates,
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "statuses": STATUSES,
        "errors": {},
    })
    return _templates().TemplateResponse(request, "courses/course_run_edit_form.html", base)


# ---- Course run edit (POST) ----

@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: int = Form(default=0),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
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

    errors: dict[str, str] = {}

    # Validate semester format (exempt for Demo)
    if status.lower() != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    # Validate dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except ValueError:
        errors["start_date"] = "Invalid start date."
        sd = None

    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        errors["end_date"] = "Invalid end date."
        ed = None

    if errors:
        # POST-Redirect-GET: redirect back to GET with flash messages for errors
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        for msg in errors.values():
            add_flash(redirect, request, msg, "error")
        return redirect

    # Validate status
    if status.lower() not in STATUSES:
        status = "active"

    instructor_id = instructor if instructor > 0 else None

    course_run.title = title.strip()
    course_run.semester = semester.strip() or None
    course_run.study_program = study_program or None
    course_run.course_level = course_level or None
    course_run.instructor_id = instructor_id
    course_run.status = status.lower()
    if sd:
        course_run.start_date = sd
    if ed:
        course_run.end_date = ed
    course_run.weeks = weeks
    course_run.excluded_weeks = excluded_weeks
    course_run.test_date_count = test_date_count

    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Test dates page (under the run's own address) ----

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
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    tests = ctx.course.tests

    # For each test date, count registrations and check if results recorded
    for td in test_dates:
        reg_count = len(td.registrations)
        has_results = any(r.result is not None for r in td.registrations)

    base.update({
        "course_run": course_run,
        "test_dates": test_dates,
        "tests": tests,
    })
    return _templates().TemplateResponse(request, "courses/course_run_test_dates.html", base)


# ---- Test date generation form (under new URL scheme, kept compatible) ----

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


# ---- Test date export (CSV) — under new run-scoped address ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/export")
def export_test_date_new(
    slug: str,
    course_run_id: int,
    test_date_id: int,
    request: Request,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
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
        score_val = ""
        if reg.result and reg.result.percentage is not None:
            score_val = reg.result.percentage
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                score_val,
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

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", response_class=HTMLResponse)
def test_results_get(
    slug: str,
    course_run_id: int,
    test_date_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .order_by(TestRegistration.registered_at)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({"course_run": course_run, "test_date": test_date, "registrations": registrations})
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/")
async def test_results_post(
    slug: str,
    course_run_id: int,
    test_date_id: int,
    request: Request,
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

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    form = await request.form()

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage_str = form.get(percentage_key, "")
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        percentage: float | None = None
        if percentage_str:
            try:
                percentage = float(percentage_str)
            except ValueError:
                pass

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        if reg.result:
            if percentage is not None:
                if percentage < 0 or percentage > 100:
                    redirect = RedirectResponse(
                        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
                    )
                    add_flash(redirect, request, "Score must be between 0 and 100.", "error")
                    return redirect
            reg.result.attended = attended
            reg.result.percentage = percentage
            reg.result.passed = passed
            reg.result.notes = notes
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
        else:
            # Validate before creating new result
            if percentage is not None:
                if percentage < 0 or percentage > 100:
                    redirect = RedirectResponse(
                        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
                    )
                    add_flash(redirect, request, "Score must be between 0 and 100.", "error")
                    return redirect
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
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect


# ---- Schedule page (under new run-scoped address) ----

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


# ---- Course run overview page ----

def _get_run_participant_overview(
    db: Session,
    course_run: CourseRun,
) -> list[dict]:
    """Get participant overview for a specific run."""
    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run.id)
        .all()
    )

    participants_data = []
    now = datetime.now(tz=BERLIN_TZ)
    calc = ProgressCalculator(db, course_run.course)

    for enrollment in enrollments:
        user = enrollment.user

        # Get pace from CourseUser
        cu = (
            db.query(CourseUser)
            .filter(CourseUser.user_id == user.id, CourseUser.course_id == course_run.course_id)
            .first()
        )
        pace = cu.pace if cu else "normal"

        unit_infos = calc.get_unit_progress_for_user(user.id)
        test_infos = calc.get_test_progress_for_user(user.id)

        # Count completed units
        completed_units = sum(
            1 for ui in unit_infos
            if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
        )
        total_units = len(unit_infos)

        # Count passed tests
        passed_tests = sum(
            1 for ti in test_infos
            if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
        )
        total_tests = len(test_infos)

        # Count failed tests
        failed_tests = sum(
            1 for ti in test_infos
            if ti.status == TestStatus.FAILED
        )

        # Count overdue units and tests
        overdue_units = sum(
            1 for ui in unit_infos
            if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
        )
        overdue_tests = sum(
            1 for ti in test_infos if ti.status == TestStatus.OVERDUE
        )

        # Determine status
        if overdue_units >= 4 or overdue_tests >= 2:
            status = "At risk"
            status_class = "status-red"
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = "Behind"
            status_class = "status-yellow"
        else:
            status = "On track"
            status_class = "status-green"

        # Get next unit (first not yet completed)
        next_unit = None
        for ui in unit_infos:
            if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                next_unit = ui.unit.title
                break

        # Get next test (first not yet passed or failed... we want first unregistered or registered-not-graded)
        next_test = None
        for ti in test_infos:
            if ti.status in (
                TestStatus.NOT_YET_DUE,
                TestStatus.OVERDUE,
                TestStatus.REGISTERED_NOT_GRADED,
            ):
                next_test = ti.test.title
                break

        participants_data.append({
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "pace": pace,
            "completed_units": completed_units,
            "total_units": total_units,
            "passed_tests": passed_tests,
            "total_tests": total_tests,
            "failed_tests": failed_tests,
            "overdue_units": overdue_units,
            "overdue_tests": overdue_tests,
            "status": status,
            "status_class": status_class,
            "next_unit": next_unit,
            "next_test": next_test,
        })

    return participants_data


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

    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # Get participants enrolled in this specific run
    participants_data = _get_run_participant_overview(db, course_run)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "Name", "Email", "Completed Units", "Total Units",
            "Passed Tests", "Total Tests", "Failed Tests",
            "Next Unit", "Next Test", "Status"
        ])
        for p in participants_data:
            writer.writerow([
                p["full_name"],
                p["email"],
                p["completed_units"],
                p["total_units"],
                p["passed_tests"],
                p["total_tests"],
                p["failed_tests"],
                p["next_unit"] or "",
                p["next_test"] or "",
                p["status"],
            ])
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={course_run.title}-overview.csv"},
        )

    base.update({
        "course_run": course_run,
        "participants_data": participants_data,
    })
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Course run enrollments page ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # Get participants enrolled in this run with pace info
    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .all()
    )

    # Build enrollment data with pace from CourseUser
    enrollment_data = []
    for e in enrollments:
        cu = (
            db.query(CourseUser)
            .filter(CourseUser.user_id == e.user_id, CourseUser.course_id == course_run.course_id)
            .first()
        )
        pace = cu.pace if cu else "normal"
        enrollment_data.append({
            "enrollment": e,
            "pace": pace,
        })

    # Get course participants NOT yet enrolled in this run (for the select)
    enrolled_user_ids = {e.user_id for e in enrollments}
    if enrolled_user_ids:
        available_participants = (
            db.query(CourseUser)
            .filter(
                CourseUser.course_id == ctx.course.id,
                CourseUser.is_participant == True,  # noqa: E712
                ~CourseUser.user_id.in_(enrolled_user_ids),
            )
            .order_by(CourseUser.user_id)
            .all()
        )
    else:
        available_participants = (
            db.query(CourseUser)
            .filter(
                CourseUser.course_id == ctx.course.id,
                CourseUser.is_participant == True,  # noqa: E712
            )
            .order_by(CourseUser.user_id)
            .all()
        )

    base.update({
        "course_run": course_run,
        "enrollments": enrollment_data,
        "available_participants": available_participants,
        "errors": {},
    })
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def course_run_enroll_participant(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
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

    # Get the course user by their CourseUser id (not user.id)
    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Check if already enrolled in this run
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
        add_flash(redirect, request, "Participant already enrolled in this run.", "error")
        return redirect

    # Determine sequence (next available)
    max_seq = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .with_entities(func.max(CourseRunEnrollment.sequence))
        .scalar()
        or 0
    )

    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=max_seq + 1,
    )
    db.add(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{user_id}/remove/")
async def course_run_remove_participant(
    slug: str,
    course_run_id: int,
    user_id: int,  # This is the User id of the participant to remove
    request: Request,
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

    # Get the enrollment
    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if not enrollment:
        raise HTTPException(status_code=404)

    # Get the username for the message before deleting
    participant = db.get(User, user_id)
    username = participant.username if participant else "Unknown"

    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect




# ---- Legacy redirect routes for backward compat ----

@router.get("/{slug}/instructor/test-dates/{test_date_id}/export")
def export_test_date_legacy(
    slug: str,
    test_date_id: int,
    request: Request,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Legacy export route — redirects to new URL."""
    test_date = db.get(TestDate, test_date_id)
    if not test_date:
        raise HTTPException(status_code=404)
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{test_date.course_run_id}/testdates/{test_date_id}/export",
        status_code=302,
    )


@router.get("/{slug}/instructor/test-dates/{test_date_id}/results/", response_class=HTMLResponse)
def test_results_get_legacy(
    slug: str,
    test_date_id: int,
    request: Request,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Legacy results route — redirects to new URL."""
    test_date = db.get(TestDate, test_date_id)
    if not test_date:
        raise HTTPException(status_code=404)
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{test_date.course_run_id}/testdates/{test_date_id}/results/",
        status_code=302,
    )


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/")
async def test_results_post_legacy(
    slug: str,
    test_date_id: int,
    request: Request,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Legacy results route — redirects to new URL."""
    test_date = db.get(TestDate, test_date_id)
    if not test_date:
        raise HTTPException(status_code=404)
    form = await request.form()
    # Re-submit to new path
    from starlette.datastructures import FormData
    resp = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{test_date.course_run_id}/testdates/{test_date_id}/results/",
        status_code=302,
    )
    # Re-process at new URL
    if "csrf_token" not in form:
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Actually process directly to avoid double redirect with POST data loss
    from app.auth import verify_csrf_token
    csrf_token = form.get("csrf_token", "")
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run_id = test_date.course_run_id
    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage_str = form.get(percentage_key, "")
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        percentage: float | None = None
        if percentage_str:
            try:
                percentage = float(percentage_str)
            except ValueError:
                pass

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        if reg.result:
            if percentage is not None:
                if percentage < 0 or percentage > 100:
                    redirect = RedirectResponse(
                        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
                    )
                    add_flash(redirect, request, "Score must be between 0 and 100.", "error")
                    return redirect
            reg.result.attended = attended
            reg.result.percentage = percentage
            reg.result.passed = passed
            reg.result.notes = notes
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
        else:
            if percentage is not None:
                if percentage < 0 or percentage > 100:
                    redirect = RedirectResponse(
                        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
                    )
                    add_flash(redirect, request, "Score must be between 0 and 100.", "error")
                    return redirect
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
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect
