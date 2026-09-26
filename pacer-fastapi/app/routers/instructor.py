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
from sqlalchemy import and_, or_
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
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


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


def _get_instructor_candidates(db: Session, course_id: int, current_user_id: int) -> list[User]:
    """Get all staff users + course instructors as candidate instructors.
    
    The run's assigned instructor (current_user if they are the one viewing) should always
    be among options.
    """
    # Staff users
    staff_users = (
        db.query(User)
        .filter(User.is_staff == True)  # noqa: E712
        .order_by(User.username)
        .all()
    )

    # Course instructors
    course_instructor_ids = (
        db.query(CourseUser.user_id)
        .filter(CourseUser.course_id == course_id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    course_instructor_ids = {row[0] for row in course_instructor_ids}

    # Combine: all staff users + any course instructors that aren't already staff
    user_ids = set(u.id for u in staff_users) | course_instructor_ids
    candidates = (
        db.query(User)
        .filter(User.id.in_(user_ids))
        .order_by(User.username)
        .all()
    )

    return candidates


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

@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status_filter: str = Query(default="all"),
    scope: str = Query(default="all"),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Handle both /courseruns and /courseruns/ - same handler."""
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Apply status filter
    if status_filter and status_filter.lower() != "all":
        query = query.filter(CourseRun.status == status_filter.lower())

    # Apply scope filter: My runs (runs assigned to current user as instructor)
    if scope.lower() in ("my", "my-run"):
        query = query.filter(CourseRun.instructor_id == current_user.id)

    course_runs = query.all()

    # Sort: semester descending (runs with no semester sort last),
    # then study program ascending, then course level ascending
    from functools import cmp_to_key

    def run_cmp(a: CourseRun, b: CourseRun) -> int:
        sem_a = a.semester if a.semester else ""
        sem_b = b.semester if b.semester else ""

        # Empty semester sorts last (return > 0 means a comes after b)
        if not sem_a and not sem_b:
            pass  # both empty, fall through to other comparisons
        elif not sem_a:
            return 1  # a has no semester, sort after b
        elif not sem_b:
            return -1  # b has no semester, sort after a

        # If both have semesters, compare descending (newer first)
        if sem_a != sem_b:
            return -1 if sem_a > sem_b else 1

        # Study program ascending
        sp_a = a.study_program or ""
        sp_b = b.study_program or ""
        if sp_a != sp_b:
            return -1 if sp_a < sp_b else 1

        # Course level ascending
        cl_a = a.course_level or ""
        cl_b = b.course_level or ""
        if cl_a != cl_b:
            return -1 if cl_a < cl_b else 1

        return 0

    course_runs.sort(key=cmp_to_key(run_cmp))

    base["course_runs"] = course_runs
    base["status_filter"] = status_filter
    base["scope"] = scope
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---- Create course run ----

@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructor_candidates = _get_instructor_candidates(db, ctx.course.id, current_user.id)
    base["instructor_candidates"] = instructor_candidates
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_course_run_post(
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
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Validate semester format (unless status is Demo)
    status_lower = status.lower().strip() if status else "active"
    semester_validated = semester.strip()
    
    if semester_validated and status_lower != "demo":
        if not SEMESTER_RE.match(semester_validated):
            redirect = RedirectResponse(
                url=f"/courses/{ctx.course.slug}/instructor/courseruns/new/", status_code=302
            )
            add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
            return redirect

    # Validate study program
    valid_programs = {"BIF", "BWI"}
    if study_program.strip() and study_program.strip() not in valid_programs:
        study_program = ""

    # Validate course level
    valid_levels = {"PRO-1", "PRO-2"}
    if course_level.strip() and course_level.strip() not in valid_levels:
        course_level = ""

    # Parse dates
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d").date()
        end = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{ctx.course.slug}/instructor/courseruns/new/", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    # Find instructor user
    instructor_id: int | None = None
    if instructor.strip():
        inst_user = db.query(User).filter(User.username == instructor.strip()).first()
        if inst_user:
            instructor_id = inst_user.id

    status_val = status_lower if status_lower in ("active", "completed", "demo") else "active"

    run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=semester_validated if semester_validated else None,
        study_program=study_program.strip() if study_program.strip() else None,
        course_level=course_level.strip() if course_level.strip() else None,
        instructor_id=instructor_id,
        status=status_val,
        start_date=start,
        end_date=end,
        weeks=weeks,
        excluded_weeks=excluded_weeks,
        test_date_count=test_date_count,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{ctx.course.slug}/instructor/courseruns/", status_code=302
    )
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Edit course run ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_course_run_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructor_candidates = _get_instructor_candidates(db, ctx.course.id, current_user.id)
    
    # Ensure current run's instructor is always in the list (even if they might have lost roles)
    if run.instructor_id and not any(u.id == run.instructor_id for u in instructor_candidates):
        existing_inst = db.get(User, run.instructor_id)
        if existing_inst:
            instructor_candidates.append(existing_inst)

    base["course_run"] = run
    base["instructor_candidates"] = instructor_candidates
    return _templates().TemplateResponse(request, "courses/course_run_edit.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_course_run_post(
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
    excluded_weeks: str = Form(default="[]"),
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

    # Validate semester format (unless status is Demo)
    status_lower = status.lower().strip() if status else "active"
    semester_validated = semester.strip()

    if semester_validated and status_lower != "demo":
        if not SEMESTER_RE.match(semester_validated):
            redirect = RedirectResponse(
                url=f"/courses/{ctx.course.slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
            )
            add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
            return redirect

    # Validate study program
    valid_programs = {"BIF", "BWI"}
    if study_program.strip() and study_program.strip() not in valid_programs:
        study_program = ""

    # Validate course level
    valid_levels = {"PRO-1", "PRO-2"}
    if course_level.strip() and course_level.strip() not in valid_levels:
        course_level = ""

    # Parse dates
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d").date()
        end = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{ctx.course.slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    # Find instructor user
    instructor_id: int | None = None
    if instructor.strip():
        inst_user = db.query(User).filter(User.username == instructor.strip()).first()
        if inst_user:
            instructor_id = inst_user.id

    status_val = status_lower if status_lower in ("active", "completed", "demo") else "active"

    run.title = title.strip()
    run.semester = semester_validated if semester_validated else None
    run.study_program = study_program.strip() if study_program.strip() else None
    run.course_level = course_level.strip() if course_level.strip() else None
    run.instructor_id = instructor_id
    run.status = status_val
    run.start_date = start
    run.end_date = end
    run.weeks = weeks
    run.excluded_weeks = excluded_weeks
    run.test_date_count = test_date_count

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{ctx.course.slug}/instructor/courseruns/", status_code=302
    )
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Course run schedule (moved under run address) ----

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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({"course_run": course_run, "excluded_weeks": excluded})
    return _templates().TemplateResponse(request, "courses/course_run_schedule.html", base)


# ---- Test dates page under run's address ----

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
        "is_test_dates_page": True,  # to distinguish from create-test-dates page
    })
    return _templates().TemplateResponse(request, "courses/course_run_test_dates.html", base)


# ---- Test date generation (via test dates page) ----

@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/")
async def course_run_test_dates_post(
    slug: str,
    course_run_id: int,
    request: Request,
    first_date: str = Form(...),
    first_time: str = Form(default="09:00"),
    interval: int = Form(default=4),
    number_of_tests: int = Form(...),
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

    if course_run.test_dates:
        # Remove existing test dates first (to avoid duplicates)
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

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/export")
def export_test_date_from_run(
    slug: str,
    course_run_id: int,
    test_date_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)
    if test_date.course_run.course_id != ctx.course.id:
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
        score_str = f"{result.percentage:.2f}" if result and result.percentage is not None else ""
        passed_str = str(result.passed).capitalize() if result and result.passed is not None else ""
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                result.attended if result else False,
                score_str,
                passed_str,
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


# ---- Test results (under test dates) ----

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
    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)
    if test_date.course_run.course_id != ctx.course.id:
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

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)
    if test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    form = await request.form()

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    validation_errors: list[str] = []

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        pct_raw = form.get(percentage_key, "")
        # Handle both str and UploadFile types from multipart form data
        if hasattr(pct_raw, "read"):
            pct_str: str = ""
        else:
            pct_str = str(pct_raw) if pct_raw else ""
        
        passed_str = form.get(passed_key, "")
        notes_raw = form.get(notes_key, "")
        if hasattr(notes_raw, "read"):
            notes: str = ""
        else:
            notes = str(notes_raw) if notes_raw else ""

        percentage: float | None = None
        if pct_str:
            try:
                percentage = float(pct_str)
            except ValueError:
                validation_errors.append(
                    f"Invalid score entered for {reg.user.full_name}. Enter a number between 0 and 100."
                )
                # Leave the field unchanged on error
                percentage = reg.result.percentage if reg.result else None
        else:
            # Empty string means no score (null)
            percentage = None

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        # Validate percentage range 0-100
        if percentage is not None and (percentage < 0 or percentage > 100):
            validation_errors.append(
                f"Score for {reg.user.full_name} must be between 0 and 100. Got {percentage}."
            )
            # Leave unchanged on error
            if reg.result:
                percentage = reg.result.percentage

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

    # If validation errors, don't commit and show error
    if validation_errors:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
        )
        for err in validation_errors:
            add_flash(redirect, request, err, "error")
        return redirect

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect
