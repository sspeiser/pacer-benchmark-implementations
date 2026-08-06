from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


def _instructor_select_options(db: Session, course_id: int) -> list[User]:
    """Every staff user of the application together with every instructor of the course."""
    staff = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    course_instructors_set = set()
    for cu in db.query(CourseUser).filter(CourseUser.course_id == course_id, CourseUser.is_instructor == True).all():  # noqa: E712
        user = db.get(User, cu.user_id)
        if user:
            course_instructors_set.add(user)
    # Deduplicate preserving order: first all staff, then any new course instructors
    seen_ids: set[int] = set()
    users_out: list[User] = []
    for u in staff:
        if u.id not in seen_ids:
            seen_ids.add(u.id)
            users_out.append(u)
    for u in sorted(course_instructors_set, key=lambda x: x.id):
        if u.id not in seen_ids:
            seen_ids.add(u.id)
            users_out.append(u)
    return users_out


# ---------------------------------------------------------------------------
# Instructor dashboard
# ---------------------------------------------------------------------------

@router.get("/{slug}/instructor", response_class=HTMLResponse)
def instructor_dashboard(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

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


# ---------------------------------------------------------------------------
# Participant overview
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Access requests
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Participants management
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Course runs list (with status filter & scope narrow)
# ---------------------------------------------------------------------------

@router.get("/{slug}/instructor/courseruns/")  # <-- trailing slash is canonical
def manage_course_runs(
    slug: str,
    request: Request,
    response: Response,
    status_filter: str = "all",  # noqa: A002 – parameter name, not a builtin
    scope: str | None = None,  # optional query param for narrow
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # Build instructor-select options and the user map (for display)
    instructors_list = _instructor_select_options(db, ctx.course.id)
    instructor_map = {u.id: u.username for u in instructors_list}

    # Base query is every run of the course
    qs = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Status filter (only applied when not "all")
    if status_filter and status_filter != "all":
        status_val = status_filter.lower()
        qs = qs.filter(CourseRun.status == status_val)

    # Scope narrow – "My runs" means only the current user's run
    if scope == "my_runs":
        instructor_id = current_user.id
        qs = qs.filter(CourseRun.instructor_id == instructor_id)

    # Sort: semester DESC (newest first), None→last, then study_program ASC, then course_level ASC
    run_list = qs.all()

    def _key(r):
        if r.semester is None:
            return ('\uffff' * 10, '~', '~')
        return (r.semester, r.study_program or '', r.course_level or '')

    # Split into with-semester and without for proper sorting
    with_sem = [r for r in run_list if r.semester is not None]
    without_sem = [r for r in run_list if r.semester is None]
    with_sem.sort(key=_key, reverse=True)
    run_list = with_sem + without_sem

    # Enrollment counts per run (column "Enrolled" counts every enrollment)
    run_enrollment_counts = {}
    if run_list:
        run_ids = [r.id for r in run_list]
        enrollments = (
            db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id.in_(run_ids))
            .all()
        )
        for e in enrollments:
            run_enrollment_counts[e.course_run_id] = run_enrollment_counts.get(e.course_run_id, 0) + 1

    def _status_label(s: str) -> str:
        return {"demo": "Demo", "completed": "Completed"}.get(s, "Active")

    def _status_class(s: str) -> str:
        return {"demo": "status-demo", "completed": "status-completed"}.get(s, "status-active")

    from markupsafe import Markup
    for run in run_list:
        label = _status_label(run.status)
        cls = _status_class(run.status)
        # Attach as string attribute (safe HTML span)
        run._status_html = Markup(f'<span class="status {cls}">{label}</span>')

    base.update({
        "course_runs": run_list,
        "instructor_options": instructors_list,
        "instructor_map": instructor_map,
        "run_enrollment_counts": run_enrollment_counts,
        "status_filter": status_filter or "all",
        "scope": scope or "all_runs",
    })
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---------------------------------------------------------------------------
# Create – GET (form) / POST (submit)
# ---------------------------------------------------------------------------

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
    run = CourseRun(
        course_id=ctx.course.id,
    )
    instructors_list = _instructor_select_options(db, ctx.course.id)
    base.update({
        "run": run,
        "instructors_list": instructors_list,
        "study_programs": ["BIF", "BWI"],
        "course_levels": ["PRO-1", "PRO-2"],
    })
    return _templates().TemplateResponse(request, "courses/manage_courserun_new.html", base)


@router.post("/{slug}/instructor/courseruns/")
async def course_run_create_post(
    slug: str,
    request: Request,
    title: str = Form(...),
    semester: str = Form(""),
    study_program: str = Form(""),
    course_level: str = Form(""),
    instructor: int = Form(default=0),  # noqa: A002
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Parse dates
    try:
        sd = date.fromisoformat(start_date)
    except (ValueError, TypeError):
        return _render_creation_errors(
            request, response, ctx, current_user, db,
            error=f"Start date '{start_date}' is not a valid date.",
        )

    try:
        ed = date.fromisoformat(end_date)
    except (ValueError, TypeError):
        return _render_creation_errors(
            request, response, ctx, current_user, db,
            error=f"End date '{end_date}' is not a valid date.",
        )

    # Validate semester format unless status is Demo
    if status != "demo":
        if not re.match(SEMESTER_RE, str(semester)):
            return _render_creation_errors(
                request, response, ctx, current_user, db,
                error="Semester must look like 2026-WS or 2026-SS.",
                semester=semester,
                study_program=study_program,
                course_level=course_level,
                status=status,
            )

    # Build instructor_id from posted value
    inst_id: int | None = None
    try:
        inst_id = int(instructor)
    except (ValueError, TypeError):
        pass  # stays None – "Needs review" on the list

    run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=str(semester).strip() if semester else None,
        study_program=str(study_program) or None,
        course_level=str(course_level) or None,
        instructor_id=inst_id,
        status=status[:20],  # cap length defensively
        start_date=sd,
        end_date=ed,
        weeks=weeks,
        test_date_count=test_date_count,
    )
    db.add(run)
    db.flush()
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/", status_code=302
    )
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


def _render_creation_errors(
    request: Request, response: Response,
    ctx: CourseContext, current_user: User, db: Session,
    error: str,
    semester: str = "",
    study_program: str = "",
    course_level: str = "",
    status: str = "active",
) -> HTMLResponse:
    """Render the create form with an error flashed into it."""
    run = CourseRun(course_id=ctx.course.id, status=status)
    run.semester = semester
    # Keep what was posted in a temp dict so templates can re-populate
    add_flash(request, response, error, "error")  # type: ignore[arg-type]
    instructors_list = _instructor_select_options(db, ctx.course.id)
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "run": run,
        "instructors_list": instructors_list,
        "study_programs": ["BIF", "BWI"],
        "course_levels": ["PRO-1", "PRO-2"],
    })
    return _templates().TemplateResponse(request, "courses/manage_courserun_new.html", base)


# ---------------------------------------------------------------------------
# Edit – GET (form) / POST (submit)
# ---------------------------------------------------------------------------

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
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404, detail="Course run not found")

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructors_list = _instructor_select_options(db, ctx.course.id)
    base.update({
        "run": run,
        "instructors_list": instructors_list,
        "study_programs": ["BIF", "BWI"],
        "course_levels": ["PRO-1", "PRO-2"],
    })
    return _templates().TemplateResponse(request, "courses/manage_courserun_edit.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    title: str = Form(...),
    semester: str = Form(""),
    study_program: str = Form(""),
    course_level: str = Form(""),
    instructor: int = Form(default=0),  # noqa: A002
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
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
        raise HTTPException(status_code=404, detail="Course run not found")

    # Parse dates
    try:
        sd = date.fromisoformat(start_date)
    except (ValueError, TypeError):
        add_flash(request, response, f"Start date '{start_date}' is not a valid date.", "error")
        return _render_edit_errors(
            request, response, ctx, current_user, db, run,
            study_program=study_program,
            course_level=course_level,
            status=status,
        )

    try:
        ed = date.fromisoformat(end_date)
    except (ValueError, TypeError):
        add_flash(request, response, f"End date '{end_date}' is not a valid date.", "error")
        return _render_edit_errors(
            request, response, ctx, current_user, db, run,
            semester=semester,
            course_level=course_level,
            status=status,
        )

    # Validate semester format unless Demo
    if status != "demo":
        if not re.match(SEMESTER_RE, str(semester)):
            add_flash(request, response, "Semester must look like 2026-WS or 2026-SS.", "error")
            return _render_edit_errors(
                request, response, ctx, current_user, db, run,
                semester=semester,
                study_program=study_program,
                course_level=course_level,
                status=status,
            )

    # instructor_id from posted value (0 → None)
    inst_id: int | None = None
    try:
        candidate = int(instructor)
        if candidate:
            inst_id = candidate
    except (ValueError, TypeError):
        pass  # stays None

    run.title = title
    run.semester = str(semester).strip() if semester else None
    run.study_program = str(study_program) or None
    run.course_level = str(course_level) or None
    run.instructor_id = inst_id
    run.status = status[:20]
    run.start_date = sd
    run.end_date = ed
    run.weeks = weeks
    run.test_date_count = test_date_count
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/", status_code=302
    )
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


def _render_edit_errors(
    request: Request, response: Response,
    ctx: CourseContext, current_user: User, db: Session,
    run: CourseRun,
    semester: str = "",
    study_program: str = "",
    course_level: str = "",
    status: str = "active",
) -> HTMLResponse:
    add_flash(request, response, "", "error")  # type: ignore[arg-type]
    instructors_list = _instructor_select_options(db, ctx.course.id)
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    for item in run.test_dates: pass  # just touch to load relationship
    base.update({
        "run": run,
        "instructors_list": instructors_list,
        "study_programs": ["BIF", "BWI"],
        "course_levels": ["PRO-1", "PRO-2"],
    })
    return _templates().TemplateResponse(request, "courses/manage_courserun_edit.html", base)


# ---------------------------------------------------------------------------
# Relocated test dates page (under each run's own address)
# ---------------------------------------------------------------------------

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_testdates_get(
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
        raise HTTPException(status_code=404, detail="Course run not found")

    existing_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )
    base.update({"course_run": course_run, "existing_dates": existing_dates})
    return _templates().TemplateResponse(request, "courses/course_run_testdates.html", base)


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
        raise HTTPException(status_code=404, detail="Course run not found")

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
    first_date: str = Form(default=""),
    first_time: str = Form(default="09:00"),
    interval: int = Form(default=4),
    number_of_tests: int = Form(default=0),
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

    start_dt: datetime | None = None
    if first_date.strip():
        try:
            start_dt = datetime.strptime(f"{first_date} {first_time}", "%Y-%m-%d %H:%M")
        except ValueError:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/", status_code=302
            )
            add_flash(redirect, request, "Invalid date/time format.", "error")
            return redirect

    if not start_dt:
        # If no first_date supplied, generate 5 test dates at some default offset from the course start
        start_dt = course_run.start_date.replace(hour=9, minute=0)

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

    for i in range(max(1, number_of_tests)):
        if current_dt.strftime("%Y-%m-%d") in skip_dates:
            current_dt += timedelta(weeks=interval)
            continue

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
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/", status_code=302
    )
    add_flash(redirect, request, f"Created {generated} test date(s).", "success")
    return redirect


# ---------------------------------------------------------------------------
# Test results (results page lives under each run's own address)
# ---------------------------------------------------------------------------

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
        raise HTTPException(status_code=404, detail="Test date not found")
    if test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404, detail="Course run not found")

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
        raise HTTPException(status_code=404, detail="Test date not found")
    if test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404, detail="Course run not found")

    form = await request.form()

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

    # Validate every percentage before storing anything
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
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/",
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
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect


# ---------------------------------------------------------------------------
# Test date export (under each run's own address)
# ---------------------------------------------------------------------------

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
    if not test_date or test_date.course_run_id != course_run_id or test_date.course_run.course_id != ctx.course.id:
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


# ---------------------------------------------------------------------------
# Course run schedule (under each run's own address)
# ---------------------------------------------------------------------------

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
        raise HTTPException(status_code=404, detail="Course run not found")

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({"course_run": course_run, "excluded_weeks": excluded})
    return _templates().TemplateResponse(request, "courses/course_run_schedule.html", base)
