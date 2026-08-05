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
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_course_context, get_current_user, is_course_admin, require_instructor
from app.models import (
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    TestDate,
    TestRegistration,
    TestResult,
    User,
)
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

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

    # Gather active runs assigned to the current instructor for sidebar links
    from sqlalchemy.orm import joinedload
    my_active_runs = (
        db.query(CourseRun)
        .options(joinedload(CourseRun.instructor))
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.status == "active",
            CourseRun.instructor_id == current_user.id,
        )
        .order_by(CourseRun.title)
        .all()
    )

    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "messages": messages,
        "csrf_token": csrf_token,
        "my_active_runs": my_active_runs,
    }


def _get_instructor_candidates(
    db: Session,
    course_id: int,
    current_instructor_id: int | None = None,
) -> list[User]:
    """Return all staff users plus all course instructors.

    The run's currently assigned instructor is always among the options.
    """
    candidates: dict[int, User] = {}

    # All staff users
    staff_users = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    for u in staff_users:
        candidates[u.id] = u

    # All course instructors
    course_instructors = (
        db.query(User)
        .join(CourseUser, User.id == CourseUser.user_id)
        .filter(CourseUser.course_id == course_id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    for u in course_instructors:
        candidates[u.id] = u

    # Ensure current instructor is always available
    if current_instructor_id is not None and current_instructor_id not in candidates:
        inst = db.get(User, current_instructor_id)
        if inst:
            candidates[current_instructor_id] = inst

    return list(candidates.values())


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
@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    slug: str,
    request: Request,
    response: Response,
    runs_scope: str = Query(default="all"),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")

    can_admin = is_course_admin(current_user, ctx)

    # Support both 'status' and 'status_filter' query params
    status_filter = request.query_params.get("status") or request.query_params.get("status_filter", "all") or "all"
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base["can_change_enrollments"] = can_admin

    # Build query for course runs with eager loading for accessed relationships
    from sqlalchemy.orm import joinedload, selectinload
    
    query = (
        db.query(CourseRun)
        .options(
            selectinload(CourseRun.test_dates),
            selectinload(CourseRun.enrollments),
            joinedload(CourseRun.instructor),
        )
        .filter(CourseRun.course_id == ctx.course.id)
    )

    # Status filter
    if status_filter and status_filter != "all":
        query = query.filter(CourseRun.status == status_filter)

    # Scope filter — "my runs" means runs assigned to current user as instructor
    if runs_scope == "mine":
        query = query.filter(CourseRun.instructor_id == current_user.id)

    # Sort: semester descending (NULL last), study program ascending, course level ascending
    # Use CASE for NULL handling in ordering
    from sqlalchemy import case
    query = query.order_by(
        case((CourseRun.semester.isnot(None), 0), else_=1),  # NULLs last
        CourseRun.semester.desc(),                           # semester DESC
        case((CourseRun.study_program.isnot(None), 0), else_=1),
        CourseRun.study_program.asc(),                        # study program ASC
        case((CourseRun.course_level.isnot(None), 0), else_=1),
        CourseRun.course_level.asc(),                          # course level ASC
    )

    course_runs = query.all()

    # Pre-compute filtered enrolled count for each run (exclude staff users)
    def _filtered_enrolled_count(course_run: CourseRun) -> int:
        """Count non-staff enrollments for a run.
        
        For Demo runs, show all enrollments (no filtering).
        For Active/Completed runs, exclude staff-users from the count.
        """
        if course_run.status == "demo":
            return len(course_run.enrollments)
        # Filter out staff users
        non_staff_ids = {
            u.id for u in db.query(User).filter(
                User.is_staff == False  # noqa: E712
            ).all()
        }
        return sum(1 for e in course_run.enrollments if e.user_id in non_staff_ids)

    enrolled_counts = {run.id: _filtered_enrolled_count(run) for run in course_runs}

    base.update({
        "course_runs": course_runs,
        "status_filter": status_filter,
        "runs_scope": runs_scope,
        "STATUS_BADGES": {
            "active": "Active",
            "completed": "Completed",
            "demo": "Demo",
        },
        "enrolled_counts": enrolled_counts,
    })
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---- Course run create ----

@router.get("/{slug}/instructor/courseruns/new", response_class=HTMLResponse)
def create_course_run_get(
    slug: str,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")

    can_admin = is_course_admin(current_user, ctx)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base["can_change_enrollments"] = can_admin

    instructor_candidates = _get_instructor_candidates(db, ctx.course.id)

    base.update({
        "instructor_candidates": instructor_candidates,
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "statuses": STATUSES,
        "default_start": date.today().strftime("%Y-%m-%d"),
        "SEMESTER_PATTERN": SEMESTER_PATTERN.pattern,
    })
    return _templates().TemplateResponse(request, "courses/create_course_run.html", base)


@router.post("/{slug}/instructor/courseruns/new")
async def create_course_run_post(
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
    excluded_weeks_list: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not is_course_admin(current_user, ctx):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    # Validate status
    if status not in STATUSES:
        status = "active"

    # Validate semester format (unless Demo)
    semester_stripped = semester.strip() if semester else ""
    if semester_stripped and status != "demo":
        if not SEMESTER_PATTERN.match(semester_stripped):
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/new", status_code=302
            )
            add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
            return redirect

    # Parse dates
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    # Parse excluded weeks
    excluded_weeks_str: str = "[]"
    if excluded_weeks_list.strip():
        try:
            excluded_list = [int(x.strip()) for x in excluded_weeks_list.split(",")]
            excluded_weeks_str = json.dumps(excluded_list)
        except (ValueError, IndexError):
            excluded_weeks_str = "[]"

    # Parse instructor_id from string
    inst_id: int | None = None
    if instructor.strip():
        try:
            inst_id = int(instructor.strip())
        except ValueError:
            pass

    new_run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=semester_stripped if semester_stripped else None,
        study_program=study_program if study_program else None,
        course_level=course_level if course_level else None,
        instructor_id=inst_id,
        status=status,
        start_date=start,
        end_date=end,
        weeks=weeks,
        excluded_weeks=excluded_weeks_str,
        test_date_count=test_date_count,
    )
    db.add(new_run)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/", status_code=302
    )
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course run edit ----

@router.get("/{slug}/instructor/courseruns/{run_id}/edit", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/{run_id}/edit/", response_class=HTMLResponse)
def edit_course_run_get(
    slug: str,
    run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")

    can_admin = is_course_admin(current_user, ctx)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base["can_change_enrollments"] = can_admin

    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    instructor_candidates = _get_instructor_candidates(
        db, ctx.course.id, current_instructor_id=course_run.instructor_id
    )

    # Parse excluded weeks into a comma-separated string for display
    try:
        ew_list = json.loads(course_run.excluded_weeks)
        excluded_weeks_str = ", ".join(str(x) for x in ew_list)
    except (json.JSONDecodeError, TypeError):
        excluded_weeks_str = ""

    base.update({
        "course_run": course_run,
        "instructor_candidates": instructor_candidates,
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "statuses": STATUSES,
        "excluded_weeks_str": excluded_weeks_str,
        "SEMESTER_PATTERN": SEMESTER_PATTERN.pattern,
    })
    return _templates().TemplateResponse(request, "courses/edit_course_run.html", base)


@router.post("/{slug}/instructor/courseruns/{run_id}/edit")
@router.post("/{slug}/instructor/courseruns/{run_id}/edit/")
async def edit_course_run_post(
    slug: str,
    run_id: int,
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
    excluded_weeks_list: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not is_course_admin(current_user, ctx):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Validate status
    if status not in STATUSES:
        status = "active"

    # Validate semester format (unless Demo)
    semester_stripped = semester.strip() if semester else ""
    if semester_stripped and status != "demo":
        if not SEMESTER_PATTERN.match(semester_stripped):
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{run_id}/edit/", status_code=302
            )
            add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
            return redirect

    # Parse dates
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    # Parse excluded weeks
    excluded_weeks_str: str = "[]"
    if excluded_weeks_list.strip():
        try:
            excluded_list = [int(x.strip()) for x in excluded_weeks_list.split(",")]
            excluded_weeks_str = json.dumps(excluded_list)
        except (ValueError, IndexError):
            excluded_weeks_str = "[]"

    # Parse instructor_id (empty string means None)
    inst_id: int | None = None
    if instructor.strip():
        try:
            inst_id = int(instructor.strip())
        except ValueError:
            pass

    course_run.title = title
    course_run.semester = semester_stripped if semester_stripped else None
    course_run.study_program = study_program if study_program else None
    course_run.course_level = course_level if course_level else None
    course_run.instructor_id = inst_id
    course_run.status = status
    course_run.start_date = start
    course_run.end_date = end
    course_run.weeks = weeks
    course_run.excluded_weeks = excluded_weeks_str
    course_run.test_date_count = test_date_count

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/", status_code=302
    )
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Test dates listing for a run (relocated) ----

@router.get("/{slug}/instructor/courseruns/{run_id}/testdates", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/{run_id}/testdates/", response_class=HTMLResponse)
def test_dates_list(
    slug: str,
    run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    test_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    base.update({
        "course_run": course_run,
        "test_dates": test_dates,
    })
    return _templates().TemplateResponse(request, "courses/run_test_dates.html", base)


# ---- Course run schedule ----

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

    # Redirect to the run's test dates page
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=302
    )
    add_flash(redirect, request, f"Created {generated} test date(s).", "success")
    return redirect


# ---- Test date export (CSV) — kept at course level for backwards compatibility ----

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
        score_val = reg.result.score if reg.result else None
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                score_val if score_val is not None else "",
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

    redirect_url = f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"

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
        score_raw = form.get(score_key, "")
        # Handle UploadFile or bytes that multipart may return
        if isinstance(score_raw, bytes):
            score_str = score_raw.decode("utf-8")
        elif hasattr(score_raw, "read"):
            score_str = ""
        else:
            score_str = str(score_raw) if score_raw else ""

        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        score: float | None = None
        if score_str:
            try:
                score = float(score_str)
            except ValueError:
                redirect_err = RedirectResponse(url=redirect_url, status_code=302)
                add_flash(redirect_err, request,
                    f"Score for {reg.user.full_name} must be a number.",
                    "error",
                )
                return redirect_err

            if score < 0 or score > 100:
                redirect_err = RedirectResponse(url=redirect_url, status_code=302)
                add_flash(redirect_err, request,
                    f"Score must be between 0 and 100 (got {score}).",
                    "error",
                )
                return redirect_err

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        if reg.result:
            reg.result.attended = attended
            # Only update score if a new value was submitted; leave existing intact otherwise
            if score_str != "":
                reg.result.score = score
            # Only update passed if an explicit choice was made; leave existing intact otherwise
            if passed_str in ("true", "false"):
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

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect


# ---- Course run overview ----

@router.get("/{slug}/instructor/courseruns/{run_id}/overview", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/{run_id}/overview/", response_class=HTMLResponse)
def course_run_overview(
    slug: str,
    run_id: int,
    request: Request,
    response: Response,
    format: str = "html",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # CSV export
    if format == "csv":
        calc = ProgressCalculator(db, ctx.course)
        participants = calc.get_run_participant_overview(run_id)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "Name", "Email", "Units", "Tests", "Failed",
            "Next Unit", "Next Test", "Status",
        ])
        for p in participants:
            writer.writerow([
                p.full_name,
                p.email,
                f"{p.completed_units}/{p.total_units}",
                f"{p.passed_tests}/{p.total_tests}",
                p.failed_tests,
                p.next_unit or "",
                p.next_test or "",
                p.status_label,
            ])
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={course_run.title}-overview.csv"},
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_run_participant_overview(run_id)

    base.update({
        "course_run": course_run,
        "participants": participants,
    })
    return _templates().TemplateResponse(request, "courses/run_overview.html", base)


# ---- Course run enrollments page ----

@router.get("/{slug}/instructor/courseruns/{run_id}/enrollments", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/{run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments_get(
    slug: str,
    run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")

    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    can_admin = is_course_admin(current_user, ctx)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base["can_change_enrollments"] = can_admin

    # Enrolled participants in this run (must be course participants)
    enrolled = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == run_id)
        .order_by(CourseRunEnrollment.enrolled_at)
        .all()
    )

    # All course participants not in this run
    enrolled_ids = {e.user_id for e in enrolled}
    avail_query = (
        db.query(CourseUser)
        .join(CourseUser.user)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .order_by(CourseUser.granted_at)
    )
    if enrolled_ids:
        avail_query = avail_query.filter(CourseUser.user_id.not_in(enrolled_ids))
    available_participants = avail_query.all()

    # Candidate runs for moving each participant.
    # For each enrolled user, find course runs they are NOT already enrolled in,
    # excluding the current run.
    all_course_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.start_date)
        .all()
    )

    candidate_runs: dict[int, list[CourseRun]] = {}
    for enrollment in enrolled:
        # Runs this user is currently enrolled in (across all course runs)
        current_run_ids = {
            er2.course_run_id
            for er2 in db.query(CourseRunEnrollment).filter(
                CourseRunEnrollment.user_id == enrollment.user_id,
                CourseRunEnrollment.course_run_id.in_({r.id for r in all_course_runs}),
            )
        }
        # Candidates: runs user is not already enrolled in, excluding current run
        candidates = [
            cr for cr in all_course_runs
            if cr.id != run_id and cr.id not in current_run_ids
        ]
        candidate_runs[enrollment.user_id] = candidates

    base.update({
        "course_run": course_run,
        "enrolled_participants": enrolled,
        "available_participants": available_participants,
        "candidate_runs": candidate_runs,
    })
    return _templates().TemplateResponse(request, "courses/run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{run_id}/enrollments")
@router.post("/{slug}/instructor/courseruns/{run_id}/enrollments/")
async def course_run_enrollments_add(
    slug: str,
    run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not is_course_admin(current_user, ctx):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Check not already enrolled
    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == run_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Participant already enrolled in this run.", "error")
        return redirect

    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=run_id,
    )
    db.add(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{run_id}/enrollments/{enrollment_id}/remove")
async def course_run_enrollment_remove(
    slug: str,
    run_id: int,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not is_course_admin(current_user, ctx):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != run_id:
        raise HTTPException(status_code=404)

    participant_name = enrollment.user.username

    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {participant_name} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{run_id}/enrollments/{enrollment_id}/move")
async def course_run_enrollment_move(
    slug: str,
    run_id: int,
    enrollment_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not is_course_admin(current_user, ctx):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != run_id:
        raise HTTPException(status_code=404)

    participant_name = enrollment.user.username

    # Remove from source run
    db.delete(enrollment)

    # Add to target run (no duplicate check needed — UI excludes already-enrolled runs)
    new_enrollment = CourseRunEnrollment(
        user_id=enrollment.user_id,
        course_run_id=target_run_id,
    )
    db.add(new_enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Moved {participant_name} to {target_run.title}.", "success")
    return redirect
