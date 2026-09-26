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
from sqlalchemy import or_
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

VALID_STUDY_PROGRAMS = ["BIF", "BWI"]
VALID_COURSE_LEVELS = ["PRO-1", "PRO-2"]
VALID_STATUSES = ["active", "completed", "demo"]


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


def _get_instructor_candidates(db: Session, course_id: int) -> list[User]:
    """Get all staff users + all instructors of the given course as candidates."""
    # Staff users
    staff_users = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    # Course instructors
    course_instructors = (
        db.query(User)
        .join(CourseUser)
        .filter(CourseUser.course_id == course_id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    # Combine deduplicating by id
    seen_ids: set[int] = set()
    result: list[User] = []
    for u in staff_users + course_instructors:
        if u.id not in seen_ids:
            seen_ids.add(u.id)
            result.append(u)
    return result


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
    status_filter: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Apply status filter if not 'all'
    if status_filter.lower() in VALID_STATUSES:
        query = query.filter(CourseRun.status == status_filter.lower())

    # Apply scope filter
    if scope == "my":
        course_instructor_ids = [
            cu.user_id
            for cu in (
                db.query(CourseUser)
                .filter(CourseUser.course_id == ctx.course.id, CourseUser.is_instructor == True)  # noqa: E712
                .all()
            )
        ]
        if current_user.id not in course_instructor_ids or not current_user.is_staff:
            query = query.filter(CourseRun.instructor_id == current_user.id)

    from sqlalchemy import text
    # Sort: semester descending (NULL last), then study_program ascending, then course_level ascending.
    # NULLs sort last due to the CASE expression.
    query = query.order_by(
        text("""
            CASE WHEN course_runs.semester IS NULL THEN 1 ELSE 0 END ASC,
            course_runs.semester DESC,
            CASE WHEN course_runs.study_program IS NULL THEN 1 ELSE 0 END ASC,
            course_runs.study_program ASC,
            CASE WHEN course_runs.course_level IS NULL THEN 1 ELSE 0 END ASC,
            course_runs.course_level ASC
        """)
    )

    course_runs = query.all()

    base.update({
        "course_runs": course_runs,
        "status_filter": status_filter,
        "scope": scope,
        "valid_statuses": VALID_STATUSES,
    })
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---- Course run create ----

@router.get("/{slug}/instructor/courseruns/new", response_class=HTMLResponse)
def create_course_run_get(
    slug: str,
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
        "valid_study_programs": VALID_STUDY_PROGRAMS,
        "valid_course_levels": VALID_COURSE_LEVELS,
        "valid_statuses": VALID_STATUSES,
    })
    return _templates().TemplateResponse(request, "courses/courserun_create.html", base)


@router.post("/{slug}/instructor/courseruns/new")
async def create_course_run_post(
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

    # Validate status
    if status.lower() not in VALID_STATUSES:
        status = "active"

    # Parse dates
    try:
        sd = date.fromisoformat(start_date)
        ed = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    # Validate semester format (unless Demo)
    if status.lower() != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            instructor_candidates = _get_instructor_candidates(db, ctx.course.id)
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/new", status_code=302
            )
            add_flash(
                redirect, request,
                "Semester must look like 2026-WS or 2026-SS.",
                "error",
            )
            # Re-render with existing form data would be ideal but flash + redirect is simpler
            return redirect

    # Validate study_program and course_level if provided
    if study_program not in VALID_STUDY_PROGRAMS:
        study_program = ""
    if course_level not in VALID_COURSE_LEVELS:
        course_level = ""

    instructor_id = None
    if instructor > 0:
        instructor_user = db.get(User, instructor)
        if instructor_user:
            instructor_candidates = _get_instructor_candidates(db, ctx.course.id)
            candidate_ids = {u.id for u in instructor_candidates}
            if instructor not in candidate_ids:
                instructor_id = None
            else:
                instructor_id = instructor

    # Create the run
    run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=semester.strip() if semester.strip() else None,
        study_program=study_program if study_program in VALID_STUDY_PROGRAMS else None,
        course_level=course_level if course_level in VALID_COURSE_LEVELS else None,
        instructor_id=instructor_id,
        status=status.lower(),
        start_date=sd,
        end_date=ed,
        weeks=weeks,
        excluded_weeks=excluded_weeks,
        test_date_count=test_date_count,
        enrollment_open=True,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns", status_code=302
    )
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course run edit ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit", response_class=HTMLResponse)
def edit_course_run_get(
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
    # Ensure current instructor is always in candidates
    if course_run.instructor_id:
        current_instr = db.get(User, course_run.instructor_id)
        if current_instr and current_instr.id not in {u.id for u in instructor_candidates}:
            instructor_candidates.append(current_instr)

    base.update({
        "course_run": course_run,
        "instructor_candidates": instructor_candidates,
        "valid_study_programs": VALID_STUDY_PROGRAMS,
        "valid_course_levels": VALID_COURSE_LEVELS,
        "valid_statuses": VALID_STATUSES,
    })
    return _templates().TemplateResponse(request, "courses/courserun_edit.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit")
async def edit_course_run_post(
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

    # Validate status
    if status.lower() not in VALID_STATUSES:
        status = "active"

    # Parse dates
    try:
        sd = date.fromisoformat(start_date)
        ed = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    # Validate semester format (unless Demo)
    if status.lower() != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit", status_code=302
            )
            add_flash(
                redirect, request,
                "Semester must look like 2026-WS or 2026-SS.",
                "error",
            )
            return redirect

    # Validate study_program and course_level if provided
    if study_program not in VALID_STUDY_PROGRAMS:
        study_program = ""
    if course_level not in VALID_COURSE_LEVELS:
        course_level = ""

    instructor_id = None
    if instructor > 0:
        instructor_user = db.get(User, instructor)
        if instructor_user:
            instructor_candidates = _get_instructor_candidates(db, ctx.course.id)
            candidate_ids = {u.id for u in instructor_candidates}
            # Ensure current assigned instructor is always allowed
            if course_run.instructor_id:
                candidate_ids.add(course_run.instructor_id)
            if instructor in candidate_ids:
                instructor_id = instructor

    # Update the run
    course_run.title = title.strip()
    course_run.semester = semester.strip() if semester.strip() else None
    course_run.study_program = study_program if study_program in VALID_STUDY_PROGRAMS else None
    course_run.course_level = course_level if course_level in VALID_COURSE_LEVELS else None
    course_run.instructor_id = instructor_id
    course_run.status = status.lower()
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


# ---- Test date generation (moved under run's address) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def test_dates_page(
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
    return _templates().TemplateResponse(request, "courses/run_test_dates.html", base)


# ---- Test date generation form (under run's address) ----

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


# ---- Test date export (CSV) - under run's address ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/export")
def export_test_date(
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

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Name", "Email", "Test", "Registered At", "Score (%)", "Passed"])
    for reg in registrations:
        score = reg.result.percentage if reg.result else None
        passed = reg.result.passed if reg.result else None
        passed_str = "Yes" if passed is True else ("No" if passed is False else "")
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                score if score is not None else "",
                passed_str,
            ]
        )

    output.seek(0)
    filename = f"test-date-{test_date_id}-{test_date.scheduled_at.strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode()),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---- Test results - under run's address ----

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

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .order_by(TestRegistration.registered_at)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({"test_date": test_date, "registrations": registrations, "course_run_id": course_run_id})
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

    form = await request.form()

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    # Validate all percentage values before saving any
    errors: list[str] = []
    parsed_data: list[dict] = []

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage_str = str(form.get(percentage_key, ""))
        passed_str = str(form.get(passed_key, ""))
        notes = str(form.get(notes_key, ""))

        pct: float | None = None
        if percentage_str:
            try:
                pct = float(percentage_str)
            except ValueError:
                errors.append(f"Score for {reg.user.full_name} is not a valid number.")
                parsed_data.append({"attended": attended, "pct": None, "passed": None, "notes": notes})
                continue

            # Validate range 0-100
            if pct < 0 or pct > 100:
                errors.append(
                    f"Score for {reg.user.full_name} must be between 0 and 100 (got {percentage_str})."
                )
                parsed_data.append({"attended": attended, "pct": None, "passed": None, "notes": notes})
                continue

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        parsed_data.append({"attended": attended, "pct": pct, "passed": passed, "notes": notes})

    # If there are validation errors, redirect back with messages
    if errors:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
        )
        for err in errors:
            add_flash(redirect, request, err, "error")
        return redirect

    # All validation passed; save results
    for i, reg in enumerate(registrations):
        data = parsed_data[i]

        if reg.result:
            reg.result.attended = data["attended"]
            reg.result.percentage = data["pct"]
            reg.result.passed = data["passed"]
            reg.result.notes = data["notes"]
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
        else:
            result = TestResult(
                test_registration_id=reg.id,
                attended=data["attended"],
                percentage=data["pct"],
                passed=data["passed"],
                notes=data["notes"],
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


# ---- Course run schedule (existing, kept for reference) ----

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
