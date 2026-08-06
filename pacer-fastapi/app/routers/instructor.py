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
from sqlalchemy import case as sa_case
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


def _templates() -> Jinja2Templates:
    from app.main import get_templates

    return get_templates()


# ---- Helpers ----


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


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
STATUS_CHOICES = ["active", "completed", "demo"]


# =====================================================================
#  Instructor dashboard
# =====================================================================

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
    course_run_count = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).count()

    base.update(
        {
            "participant_count": participant_count,
            "pending_requests": pending_requests,
            "course_run_count": course_run_count,
        }
    )
    return _templates().TemplateResponse(request, "courses/instructor_dashboard.html", base)


# =====================================================================
#  Participant overview
# =====================================================================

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


# =====================================================================
#  Access requests
# =====================================================================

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


# =====================================================================
#  Participants management
# =====================================================================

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


# =====================================================================
#  COURSE RUNS — list with filter & sort
# =====================================================================

@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs_list(
    request: Request,
    response: Response,
    slug: str,
    status_filter: str | None = Query(default=None),
    scope: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    ctx: CourseContext = Depends(require_instructor),
    db: Session = Depends(get_db),
):
    # Default filter values (URL shows "all" + "All runs" as defaults)
    status_filter = status_filter or "all"
    scope = scope or "all_runs"

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    if status_filter and status_filter != "all":
        query = query.filter(CourseRun.status == status_filter)

    if scope == "my_runs" and current_user.is_staff:
        query = query.filter(CourseRun.instructor_id == current_user.id)

    # Sort: semester descending (unset = Needs review sorts last), study program asc, course level asc
    course_runs = (
        query.order_by(
            sa_case(
                CourseRun.semester == None,  # noqa: E711
                then=1,
                else_=0,
            ),
            CourseRun.semester.desc(),
            CourseRun.study_program.asc(),
            CourseRun.course_level.asc(),
        ).all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_runs": course_runs,
            "_status_filter": status_filter,
            "_scope": scope,
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# =====================================================================
#  COURSE RUN — create (GET + POST)
# =====================================================================

@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_create_get(
    request: Request,
    response: Response,
    slug: str,
    current_user: User = Depends(get_current_user),
    ctx: CourseContext = Depends(require_instructor),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructors = _fetch_instructor_candidates(db, ctx.course)
    base.update(
        {
            "heading": "Create course run",
            "submit_label": "Create course run",
            "run": None,
            "_excluded_wl": [],
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "instructors": instructors,
            "_action_url": f"/courses/{slug}/instructor/courseruns/new/",
        }
    )
    return _templates().TemplateResponse(request, "courses/create_edit_courserun.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_create_post(
    slug: str,
    request: Request,
    csrf_token: str = Form(...),
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_raw: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    test_date_count: int = Form(default=6),
    excluded_weeks_raw: str = Form(default=""),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Validate semester format (not enforced for Demo)
    semester_invalid = False
    if status != "demo":
        if semester and not SEMESTER_PATTERN.match(semester):
            semester_invalid = True
    elif not semester:
        # Demo with explicit empty semester is allowed
        pass

    if semester_invalid:
        redirect_url = f"/courses/{slug}/instructor/courseruns/new/"
        return _add_validation_error(url=redirect_url, request=request, message="Semester must look like 2026-WS or 2026-SS.")

    # Parse dates
    try:
        sd = date.fromisoformat(start_date)
        ed = date.fromisoformat(end_date)
    except ValueError:
        redirect_url = f"/courses/{slug}/instructor/courseruns/new/"
        return _add_validation_error(url=redirect_url, request=request, message="Invalid date format.")

    # Validate statuses
    if status not in STATUS_CHOICES:
        status = "active"

    # Parse instructor
    instructor_id: int | None = None
    if instructor_raw and instructor_raw.strip():
        try:
            instructor_id = int(instructor_raw)
            user = db.get(User, instructor_id)
            if not user or not user.is_active:
                instructor_id = None
        except ValueError:
            instructor_id = None

    # Parse excluded weeks
    try:
        excl = [int(x.strip()) for x in excluded_weeks_raw.split(",") if x.strip()]
    except (ValueError, TypeError):
        excl = []

    run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=semester if semester else None,
        study_program=study_program if study_program else None,
        course_level=course_level if course_level else None,
        instructor_id=instructor_id,
        status=status,
        start_date=sd,
        end_date=ed,
        weeks=max(1, min(52, weeks)),
        test_date_count=max(0, min(52, test_date_count)),
    )
    db.add(run)
    db.flush()

    # Write excluded weeks (save as JSON array of ints for consistency with any downstream parse)
    run.excluded_weeks = json.dumps(excl) if excl else "[]"
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/",
        status_code=302,
    )
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# =====================================================================
#  COURSE RUN — edit (GET + POST)
# =====================================================================

@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def course_run_edit_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    ctx: CourseContext = Depends(require_instructor),
    db: Session = Depends(get_db),
):
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404, detail="Course run not found")

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructors = _fetch_instructor_candidates(db, ctx.course)

    # Parse existing excluded weeks for display
    try:
        excluded_wl = json.loads(run.excluded_weeks) if run.excluded_weeks else []
        if not isinstance(excluded_wl, list):
            excluded_wl = []
    except (json.JSONDecodeError, TypeError):
        excluded_wl = []

    base.update(
        {
            "heading": "Edit course run",
            "submit_label": "Save changes",
            "run": run,
            "_excluded_wl": excluded_wl,
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "instructors": instructors,
            "_action_url": f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/",
        }
    )
    return _templates().TemplateResponse(request, "courses/create_edit_courserun.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    csrf_token: str = Form(...),
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_raw: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    test_date_count: int = Form(default=6),
    excluded_weeks_raw: str = Form(default=""),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404, detail="Course run not found")

    # Semester format validation (not enforced for Demo)
    if status != "demo" and semester and not SEMESTER_PATTERN.match(semester):
        redirect_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/"
        return _add_validation_error(url=redirect_url, request=request, message="Semester must look like 2026-WS or 2026-SS.")

    try:
        sd = date.fromisoformat(start_date)
        ed = date.fromisoformat(end_date)
    except ValueError:
        redirect_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/"
        return _add_validation_error(url=redirect_url, request=request, message="Invalid date format.")

    if status not in STATUS_CHOICES:
        status = "active"

    instructor_id: int | None = None
    if instructor_raw and instructor_raw.strip():
        try:
            iid = int(instructor_raw)
            user = db.get(User, iid)
            if user and user.is_active:
                instructor_id = iid
        except ValueError:
            instructor_id = None

    try:
        excl = [int(x.strip()) for x in excluded_weeks_raw.split(",") if x.strip()]
    except (ValueError, TypeError):
        excl = []

    run.title = title or run.title
    run.semester = semester if semester else None
    run.study_program = study_program if study_program else None
    run.course_level = course_level if course_level else None
    run.instructor_id = instructor_id
    run.status = status
    run.start_date = sd
    run.end_date = ed
    run.weeks = max(1, min(52, weeks))
    run.test_date_count = max(0, min(52, test_date_count))
    run.excluded_weeks = json.dumps(excl) if excl else "[]"
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/",
        status_code=302,
    )
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# =====================================================================
#  COURSE RUN — test dates detail page (GET)
# =====================================================================

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates_detail(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    ctx: CourseContext = Depends(require_instructor),
    db: Session = Depends(get_db),
):
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404, detail="Course run not found")

    test_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )
    tests = ctx.course.tests  # default set of tests to associate with new dates
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": run,
            "test_dates": test_dates,
            "tests": tests,
            "_create_test_dates_url": f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/generate/",
        }
    )
    return _templates().TemplateResponse(request, "courses/run_test_dates.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/generate/")
async def generate_test_dates(
    slug: str,
    course_run_id: int,
    request: Request,
    first_date: str = Form(...),
    first_time: str = Form(default="09:00"),
    interval: int = Form(default=4),
    number_of_tests: int = Form(default=6),
    remove_existing: bool = Form(default=False),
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

    try:
        start_dt = datetime.strptime(f"{first_date} {first_time}", "%Y-%m-%d %H:%M")
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=302
        )
        add_flash(redirect, request, "Invalid date/time format.", "error")
        return redirect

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

    for _i in range(number_of_tests):
        if generated >= number_of_tests:
            break

        reg_deadline = datetime(current_dt.year, current_dt.month, current_dt.day, 0, 0,
                                tzinfo=BERLIN_TZ) - timedelta(seconds=1)

        test_id_val = tests[generated].id if generated < len(tests) else None

        td = TestDate(
            course_run_id=course_run_id,
            test_id=test_id_val,
            scheduled_at=current_dt.replace(tzinfo=BERLIN_TZ),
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


# =====================================================================
#  COURSE RUN — schedule detail (GET)
# =====================================================================

@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule/", response_class=HTMLResponse)
def course_run_schedule_detail(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    ctx: CourseContext = Depends(require_instructor),
    db: Session = Depends(get_db),
):
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404, detail="Course run not found")

    try:
        excluded = json.loads(run.excluded_weeks) if run.excluded_weeks else []
        if not isinstance(excluded, list):
            excluded = []
    except (json.JSONDecodeError, TypeError):
        excluded = []

    # Compute weeks and dates
    weeks_list = list(range(1, run.weeks + 1))
    test_date_weeks: set[int] = set()
    week_dates: dict[int, list[str]] = {}
    current_date = run.start_date
    for w in range(run.weeks):
        if len(week_dates) >= run.weeks:
            break
        wn = w + 1
        if wn not in excluded:
            d = current_date.strftime("%d.%m.")
            week_dates[wn] = [d]

        # Check if a test date falls on this week's Monday (convention)
        for td in run.test_dates:
            td_d = td.scheduled_at.date() if hasattr(td, "scheduled_at") else None
            if td_d and current_date <= td_d < current_date + timedelta(days=7):
                test_date_weeks.add(wn)

        current_date += timedelta(days=7)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": run,
            "weeks_list": weeks_list,
            "week_dates": week_dates,
            "test_date_weeks": test_date_weeks,
        }
    )
    return _templates().TemplateResponse(request, "courses/run_schedule.html", base)


# =====================================================================
#  Test date export (CSV) — kept functional
# =====================================================================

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


# =====================================================================
#  Test results
# =====================================================================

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


# =====================================================================
#  Helpers
# =====================================================================

def _fetch_instructor_candidates(db: Session, course: Course) -> list[User]:
    """Return every staff user + every instructor of this course as candidates."""
    staff = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    course_instructors = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == course.id,
            CourseUser.is_instructor == True,  # noqa: E712
        )
        .with_entities(CourseUser.user)  # type: ignore[attr-defined]
        .all()
    )
    # Flatten to user list
    instructor_users = [cu.user for cu in course_instructors] if course_instructors else []

    # Merge, dedupe by id
    seen = set()
    result: list[User] = []
    for u in staff + instructor_users:
        oid = getattr(u, "id", None) or 0
        if oid not in seen:
            seen.add(oid)
            result.append(u)
    return result


def _add_validation_error(redirect_url: str, request: Request, message: str) -> RedirectResponse:
    """Convenience redirect helper that flashes an error message."""
    r = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(r, request, message, "error")
    return r
