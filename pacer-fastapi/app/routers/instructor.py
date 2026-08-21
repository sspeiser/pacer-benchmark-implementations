from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timedelta
from functools import cmp_to_key
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, selectinload

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import (
    CourseContext,
    get_current_user,
    require_course_access,
    require_instructor,
    require_run_manager,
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
    my_active_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.status == "active",
            CourseRun.instructor_id == current_user.id,
        )
        .order_by(CourseRun.start_date, CourseRun.id)
        .all()
    )
    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "my_active_runs": my_active_runs,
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
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."
RUN_STATUSES = ("active", "completed", "demo")
STUDY_PROGRAMS = ("BIF", "BWI")
COURSE_LEVELS = ("PRO-1", "PRO-2")
STATUS_LABELS = {"active": "Active", "completed": "Completed", "demo": "Demo"}


def _compare_runs(a: CourseRun, b: CourseRun) -> int:
    """Semester descending (unset last), then study program, then course level ascending (unset last)."""

    def _cmp(a_val: str | None, b_val: str | None, descending: bool) -> int:
        if (a_val is None) != (b_val is None):
            return 1 if a_val is None else -1
        if a_val is None:
            return 0
        assert b_val is not None
        if a_val != b_val:
            if descending:
                return -1 if a_val > b_val else 1
            return -1 if a_val < b_val else 1
        return 0

    return (
        _cmp(a.semester, b.semester, descending=True)
        or _cmp(a.study_program, b.study_program, descending=False)
        or _cmp(a.course_level, b.course_level, descending=False)
    )


def _instructor_candidates(
    db: Session,
    course: Course,
    current_instructor_id: int | None,
) -> list[User]:
    """Every staff user of the application together with every instructor of the course.

    The run's currently assigned instructor, if any, is always among the options.
    """
    candidate_ids = {
        u.id
        for u in db.query(User)
        .filter(User.is_staff == True)  # noqa: E712
        .all()
    }
    candidate_ids |= {
        cu.user_id
        for cu in db.query(CourseUser)
        .filter(CourseUser.course_id == course.id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    }
    if current_instructor_id is not None:
        candidate_ids.add(current_instructor_id)
    if not candidate_ids:
        return []
    return db.query(User).filter(User.id.in_(candidate_ids)).order_by(User.username).all()


def _parse_excluded_weeks(raw: str) -> list[int]:
    weeks: list[int] = []
    for part in re.split(r"[,\s]+", raw.strip()):
        if not part:
            continue
        try:
            week = int(part)
        except ValueError:
            continue
        if week >= 1 and week not in weeks:
            weeks.append(week)
    return weeks


def _normalize_run_values(
    title: str,
    semester: str,
    study_program: str,
    course_level: str,
    instructor: str,
    status: str,
    start_date: str,
    end_date: str,
    weeks: int,
    excluded_weeks: str,
    test_date_count: int,
) -> tuple[dict | None, str | None]:
    """Validate and normalize run form values.

    Returns ``(values, None)`` on success or ``(None, error_message)`` when the
    form must be re-rendered. A *Demo* run is exempt from the semester format
    rule; every other status requires a semester like ``2026-WS``.
    """
    normalized_status = status if status in RUN_STATUSES else "active"
    sem = semester.strip()
    # A non-empty semester must match the format (a *Demo* run is exempt).
    # An empty semester means "not set yet" and is stored as unset.
    if sem and normalized_status != "demo" and not SEMESTER_RE.match(sem):
        return None, SEMESTER_ERROR
    if not title.strip():
        return None, "Title is required."
    try:
        start = date.fromisoformat(start_date.strip())
        end = date.fromisoformat(end_date.strip())
    except ValueError:
        return None, "Start and end date are required."

    instructor_id: int | None = None
    if instructor.strip():
        try:
            instructor_id = int(instructor)
        except ValueError:
            instructor_id = None

    values = {
        "title": title.strip(),
        "semester": sem or None,
        "study_program": study_program if study_program in STUDY_PROGRAMS else None,
        "course_level": course_level if course_level in COURSE_LEVELS else None,
        "instructor_id": instructor_id,
        "status": normalized_status,
        "start_date": start,
        "end_date": end,
        "weeks": weeks if weeks >= 1 else 12,
        "excluded_weeks": _parse_excluded_weeks(excluded_weeks),
        "test_date_count": test_date_count if test_date_count >= 0 else 6,
    }
    return values, None


def _default_run_values() -> dict:
    return {
        "title": "",
        "semester": "",
        "study_program": "",
        "course_level": "",
        "instructor_id": None,
        "status": "active",
        "start_date": "",
        "end_date": "",
        "weeks": 12,
        "excluded_weeks": "",
        "test_date_count": 6,
    }


def _run_form_ctx(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    *,
    course_run: CourseRun | None,
    heading: str,
    submit_label: str,
    form_error: str | None,
    values: dict,
) -> dict:
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    current_instructor_id = course_run.instructor_id if course_run else None
    base.update(
        {
            "heading": heading,
            "submit_label": submit_label,
            "form_error": form_error,
            "values": values,
            "candidates": _instructor_candidates(db, ctx.course, current_instructor_id),
            "status_labels": STATUS_LABELS,
        }
    )
    return base


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    course_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .options(
            selectinload(CourseRun.enrollments),
            selectinload(CourseRun.test_dates),
        )
        .all()
    )

    # Defaults show every run of the course; a status filter or a scope narrows it.
    status_filter = request.query_params.get("status", "all")
    if status_filter not in (*RUN_STATUSES, "all"):
        status_filter = "all"
    if status_filter != "all":
        course_runs = [r for r in course_runs if r.status == status_filter]

    scope = request.query_params.get("scope", "all")
    if scope not in ("my", "all"):
        scope = "all"
    if scope == "my":
        course_runs = [r for r in course_runs if r.instructor_id == current_user.id]

    course_runs.sort(key=cmp_to_key(_compare_runs))

    # The Enrolled figure excludes staff-role users and every enrollment made
    # in a Demo run — neither contributes to any list or count.
    enrolled_counts = {
        run.id: 0
        if run.status == "demo"
        else sum(1 for e in run.enrollments if not e.user.is_staff)
        for run in course_runs
    }

    base.update(
        {
            "course_runs": course_runs,
            "status_filter": status_filter,
            "scope": scope,
            "status_labels": STATUS_LABELS,
            "enrolled_counts": enrolled_counts,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _run_form_ctx(
        request,
        response,
        ctx,
        current_user,
        db,
        course_run=None,
        heading="Create course run",
        submit_label="Create course run",
        form_error=None,
        values=_default_run_values(),
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_course_run(
    slug: str,
    request: Request,
    response: Response,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    values, error = _normalize_run_values(
        title, semester, study_program, course_level, instructor, status,
        start_date, end_date, weeks, excluded_weeks, test_date_count,
    )
    if values is None:
        echo = _default_run_values()
        echo.update(
            title=title,
            semester=semester,
            study_program=study_program,
            course_level=course_level,
            instructor_id=int(instructor) if instructor.strip().isdigit() else None,
            status=status if status in RUN_STATUSES else "active",
            start_date=start_date,
            end_date=end_date,
            weeks=weeks,
            excluded_weeks=excluded_weeks,
            test_date_count=test_date_count,
        )
        base = _run_form_ctx(
            request,
            response,
            ctx,
            current_user,
            db,
            course_run=None,
            heading="Create course run",
            submit_label="Create course run",
            form_error=error,
            values=echo,
        )
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    if values["instructor_id"] is not None and db.get(User, values["instructor_id"]) is None:
        values["instructor_id"] = None

    course_run = CourseRun(
        course_id=ctx.course.id,
        title=values["title"],
        semester=values["semester"],
        study_program=values["study_program"],
        course_level=values["course_level"],
        instructor_id=values["instructor_id"],
        status=values["status"],
        start_date=values["start_date"],
        end_date=values["end_date"],
        weeks=values["weeks"],
        excluded_weeks=json.dumps(values["excluded_weeks"]),
        test_date_count=values["test_date_count"],
        enrollment_open=True,
    )
    db.add(course_run)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_CREATE", "course_run", course_run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_course_run_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    values = _default_run_values()
    values.update(
        title=course_run.title,
        semester=course_run.semester or "",
        study_program=course_run.study_program or "",
        course_level=course_run.course_level or "",
        instructor_id=course_run.instructor_id,
        status=course_run.status if course_run.status in RUN_STATUSES else "active",
        start_date=course_run.start_date.isoformat(),
        end_date=course_run.end_date.isoformat(),
        weeks=course_run.weeks,
        excluded_weeks=", ".join(str(w) for w in excluded),
        test_date_count=course_run.test_date_count,
    )

    base = _run_form_ctx(
        request,
        response,
        ctx,
        current_user,
        db,
        course_run=course_run,
        heading="Edit course run",
        submit_label="Save changes",
        form_error=None,
        values=values,
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_course_run(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    values, error = _normalize_run_values(
        title, semester, study_program, course_level, instructor, status,
        start_date, end_date, weeks, excluded_weeks, test_date_count,
    )
    if values is None:
        echo = _default_run_values()
        echo.update(
            title=title,
            semester=semester,
            study_program=study_program,
            course_level=course_level,
            instructor_id=int(instructor) if instructor.strip().isdigit() else None,
            status=status if status in RUN_STATUSES else "active",
            start_date=start_date,
            end_date=end_date,
            weeks=weeks,
            excluded_weeks=excluded_weeks,
            test_date_count=test_date_count,
        )
        base = _run_form_ctx(
            request,
            response,
            ctx,
            current_user,
            db,
            course_run=course_run,
            heading="Edit course run",
            submit_label="Save changes",
            form_error=error,
            values=echo,
        )
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    if values["instructor_id"] is not None and db.get(User, values["instructor_id"]) is None:
        values["instructor_id"] = None

    course_run.title = values["title"]
    course_run.semester = values["semester"]
    course_run.study_program = values["study_program"]
    course_run.course_level = values["course_level"]
    course_run.instructor_id = values["instructor_id"]
    course_run.status = values["status"]
    course_run.start_date = values["start_date"]
    course_run.end_date = values["end_date"]
    course_run.weeks = values["weeks"]
    course_run.excluded_weeks = json.dumps(values["excluded_weeks"])
    course_run.test_date_count = values["test_date_count"]
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_UPDATE", "course_run", course_run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule/", response_class=HTMLResponse)
def course_run_schedule_detail(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_manager),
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

    base.update({"course_run": course_run, "excluded_weeks": excluded, "status_labels": STATUS_LABELS})
    return _templates().TemplateResponse(request, "courses/course_run_schedule.html", base)


# ---- Course run overview ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
def course_run_overview(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    format: str = "html",
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_run_participant_overview(course_run)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Name",
                "Email",
                "Completed Units",
                "Total Units",
                "Passed Tests",
                "Total Tests",
                "Test failures",
                "Open failures",
                "Days since last attended",
                "Registered ahead",
                "Status",
            ]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.email,
                    p.completed_units,
                    p.total_units,
                    p.passed_tests,
                    p.total_tests,
                    p.failed_sittings,
                    p.open_failures if p.open_failures is not None else "",
                    p.days_since_last_attended if p.days_since_last_attended is not None else "",
                    "yes" if p.registered_ahead else "",
                    p.status.label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={slug}-run-{course_run.id}-overview.csv"},
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": calc.get_run_next_test_summary(participants),
            "status_labels": STATUS_LABELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Student detail (read-only) ----

@router.get("/{slug}/instructor/students/{user_id}/", response_class=HTMLResponse)
def student_detail(
    slug: str,
    user_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A read-only overview of one student across their whole history in the course."""
    student = db.get(User, user_id)
    if student is None:
        raise HTTPException(status_code=404)

    course_user = (
        db.query(CourseUser)
        .filter(CourseUser.user_id == user_id, CourseUser.course_id == ctx.course.id)
        .first()
    )
    if course_user is None:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    stats = calc.get_participant_stats(user_id)
    next_test = db.get(Test, stats.next_test_id) if stats.next_test_id is not None else None

    # Runs the student is or was enrolled in — Demo runs contribute to no list
    # or figure, consistent with the run overview.
    enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRun.course_id == ctx.course.id,
            CourseRun.status != "demo",
        )
        .order_by(CourseRun.start_date, CourseRunEnrollment.sequence)
        .all()
    )
    runs = [(e.course_run, e.sequence) for e in enrollments]

    # Finished and in-progress units, in unit order.
    unit_infos = calc.get_unit_progress_for_user(user_id)
    finished_units = [
        ui for ui in unit_infos if ui.progress is not None and ui.progress.finished_at is not None
    ]
    in_progress_units = [
        ui
        for ui in unit_infos
        if ui.progress is not None
        and ui.progress.started_at is not None
        and ui.progress.finished_at is None
    ]

    # Every registration, in test order — the full sitting history.
    sittings = (
        db.query(TestRegistration)
        .join(TestRegistration.test)
        .join(TestRegistration.test_date)
        .filter(Test.course_id == ctx.course.id, TestRegistration.user_id == user_id)
        .order_by(Test.running_number, TestDate.scheduled_at, TestRegistration.id)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "student": student,
            "pace": course_user.pace,
            "stats": stats,
            "next_test": next_test,
            "runs": runs,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "sittings": sittings,
            "status_labels": STATUS_LABELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/student_detail.html", base)


# ---- Course run enrollments ----

# Only an instructor of the course (or a staff user) may change enrollments;
# anyone else with course access may view the list, without the controls.


def _can_manage_enrollments(ctx: CourseContext, current_user: User) -> bool:
    return ctx.is_instructor or current_user.is_staff


def _refuse_enrollment_change(slug: str, course_run_id: int) -> RedirectResponse:
    """Send a non-privileged attempt back to the enrollments page, which states the reason."""
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )


@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .order_by(CourseRunEnrollment.enrolled_at, CourseRunEnrollment.id)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}
    candidates = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .order_by(CourseUser.granted_at)
        .all()
    )
    candidates = [cu for cu in candidates if cu.user_id not in enrolled_user_ids]

    # Move candidates per enrollment: every other run of the course the
    # participant is not already enrolled in (the run being moved from is
    # never among them, nor is any run they already hold).
    all_course_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.start_date, CourseRun.id)
        .all()
    )
    held_runs_by_user: dict[int, set[int]] = {}
    all_enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(CourseRun.course_id == ctx.course.id)
        .all()
    )
    for e in all_enrollments:
        held_runs_by_user.setdefault(e.user_id, set()).add(e.course_run_id)

    move_options: dict[int, list[CourseRun]] = {}
    for e in enrollments:
        held = held_runs_by_user.get(e.user_id, set())
        options = [r for r in all_course_runs if r.id not in held]
        if options:
            move_options[e.id] = options

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "candidates": candidates,
            "move_options": move_options,
            "status_labels": STATUS_LABELS,
            "can_manage": _can_manage_enrollments(ctx, current_user),
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/enroll/")
async def course_run_enroll(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: str = Form(default=""),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage_enrollments(ctx, current_user):
        return _refuse_enrollment_change(slug, course_run_id)

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = None
    if course_user_id.strip().isdigit():
        course_user = db.get(CourseUser, int(course_user_id))
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    back = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=back, status_code=302)
        add_flash(
            redirect,
            request,
            f"{course_user.user.username} is already enrolled in {course_run.title}.",
            "warning",
        )
        return redirect

    enrollment_count = (
        db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id == course_run_id).count()
    )
    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=enrollment_count + 1,
    )
    db.add(enrollment)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_ENROLL", "course_run_enrollment", enrollment.id)

    redirect = RedirectResponse(url=back, status_code=302)
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove/")
async def course_run_remove(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage_enrollments(ctx, current_user):
        return _refuse_enrollment_change(slug, course_run_id)

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run.id:
        raise HTTPException(status_code=404)

    username = enrollment.user.username
    db.delete(enrollment)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_REMOVE", "course_run_enrollment", enrollment_id)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move/")
async def course_run_move(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    target_run_id: str = Form(default=""),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage_enrollments(ctx, current_user):
        return _refuse_enrollment_change(slug, course_run_id)

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run.id:
        raise HTTPException(status_code=404)

    target_run = None
    if target_run_id.strip().isdigit():
        target_run = db.get(CourseRun, int(target_run_id))
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    username = enrollment.user.username
    back = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == enrollment.user_id,
            CourseRunEnrollment.course_run_id == target_run.id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=back, status_code=302)
        add_flash(
            redirect,
            request,
            f"{username} is already enrolled in {target_run.title}.",
            "warning",
        )
        return redirect

    target_count = (
        db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id == target_run.id).count()
    )
    db.delete(enrollment)
    db.flush()
    moved = CourseRunEnrollment(
        user_id=enrollment.user_id,
        course_run_id=target_run.id,
        sequence=target_count + 1,
    )
    db.add(moved)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_MOVE", "course_run_enrollment", moved.id)

    redirect = RedirectResponse(url=back, status_code=302)
    add_flash(redirect, request, f"Moved {username} to {target_run.title}.", "success")
    return redirect


# ---- Test dates (per run) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_manager),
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

    base.update(
        {
            "course_run": course_run,
            "existing_dates": existing_dates,
            "tests": tests,
            "status_labels": STATUS_LABELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_test_dates.html", base)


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
    ctx: CourseContext = Depends(require_run_manager),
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
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=302
    )
    add_flash(redirect, request, f"Created {generated} test date(s).", "success")
    return redirect


# ---- Legacy test-dates URL (relocated to /testdates/) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/")
def legacy_create_test_dates_get(slug: str, course_run_id: int):
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=307
    )


@router.post("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/")
async def legacy_create_test_dates_post(slug: str, course_run_id: int, request: Request):
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=307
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
    writer.writerow(["Name", "Email", "Test", "Registered At", "Percentage"])
    for reg in registrations:
        score = reg.result.score if reg.result else None
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                score if score is not None else "",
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

    # Data-quality signal: a recorded outcome (pass/fail or score) for a
    # participant who is not marked as attended is contradictory — attendance
    # is authoritative, so the result is reported as a test not taken.
    unattended_results = [
        reg.user.full_name
        for reg in registrations
        if reg.result is not None
        and not reg.result.attended
        and (reg.result.passed is not None or reg.result.score is not None)
    ]

    tests = ctx.course.tests
    participants = (
        db.query(CourseUser)
        .filter(CourseUser.course_id == ctx.course.id, CourseUser.is_participant == True)  # noqa: E712
        .order_by(CourseUser.granted_at, CourseUser.id)
        .all()
    )

    # Each participant's next not-yet-passed test — the default target for a
    # walk-in or a re-pointed registration.
    default_test_by_user: dict[int, int | None] = {}
    for cu in participants:
        nxt = _next_not_passed_test(db, ctx.course, cu.user_id)
        default_test_by_user[cu.user_id] = nxt.id if nxt is not None else None
    for reg in registrations:
        if reg.user_id not in default_test_by_user:
            nxt = _next_not_passed_test(db, ctx.course, reg.user_id)
            default_test_by_user[reg.user_id] = nxt.id if nxt is not None else None

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "unattended_results": unattended_results,
            "tests": tests,
            "participants": participants,
            "default_test_by_user": default_test_by_user,
            "add_default_test_id": (
                default_test_by_user[participants[0].user_id] if participants else None
            ),
        }
    )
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

    rejected_scores: list[str] = []

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        score_key = f"score_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        score_str = form.get(score_key, "")
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        # Score is a 0-100 percentage. An empty or invalid field never changes
        # the stored score (rejecting out-of-range values surfaces the reason);
        # only a valid entered percentage replaces it.
        score: float | None = reg.result.score if reg.result else None
        if score_str:
            try:
                candidate = float(str(score_str))
            except ValueError:
                candidate = None
            if candidate is None or not (0 <= candidate <= 100):
                rejected_scores.append(
                    f"{reg.user.full_name}: {score_str!r} is not a percentage between 0 and 100"
                )
            else:
                score = candidate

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
    if rejected_scores:
        add_flash(
            redirect,
            request,
            "Some scores were not saved: " + "; ".join(rejected_scores) + ".",
            "error",
        )
    else:
        add_flash(redirect, request, "Test results saved.", "success")
    return redirect


# ---- Walk-in registration and test corrections on the results page ----
#
# These correct the recorded state to match what actually happened — on the
# exam day and afterwards. They never touch a score or pass/fail value, and
# they are not blocked by a registration deadline or by the test date having
# already passed.


def _display_name(user: User) -> str:
    return user.username or user.full_name


def _next_not_passed_test(db: Session, course: Course, user_id: int) -> Test | None:
    """The course's lowest-numbered test with no recorded passing result for the user.

    A passing result is one where the user attended and was graded as having
    passed; a failed, missed, ungraded or merely registered test does not count
    as passed. Returns ``None`` when the user has passed every test.
    """
    for test in sorted(course.tests, key=lambda t: t.running_number):
        passing = (
            db.query(TestResult)
            .join(TestRegistration, TestResult.test_registration_id == TestRegistration.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .first()
            is not None
        )
        if not passing:
            return test
    return None


def _course_test(db: Session, course: Course, raw: str) -> Test | None:
    if not raw.strip() or not raw.strip().isdigit():
        return None
    test = db.get(Test, int(raw.strip()))
    if test is None or test.course_id != course.id:
        return None
    return test


def _resolve_target_test(
    db: Session,
    course: Course,
    user_id: int,
    raw_test_id: str,
    back: str,
    request: Request,
    participant: User,
) -> Test | RedirectResponse:
    """Resolve the test an add/change applies to.

    An explicitly chosen test wins; otherwise the user's next not-yet-passed
    test is the default. Returns a redirect (to refuse) when no target exists.
    """
    if raw_test_id.strip():
        target = _course_test(db, course, raw_test_id)
        if target is None:
            raise HTTPException(status_code=404)
        return target
    target = _next_not_passed_test(db, course, user_id)
    if target is not None:
        return target
    redirect = RedirectResponse(url=back, status_code=303)
    add_flash(
        redirect,
        request,
        f"{_display_name(participant)} has a passing result for every test — choose a test explicitly.",
        "error",
    )
    return redirect


def _refuse_duplicate(
    back: str,
    request: Request,
    participant: User,
    target: Test,
) -> RedirectResponse:
    redirect = RedirectResponse(url=back, status_code=303)
    add_flash(
        redirect,
        request,
        f"{_display_name(participant)} is already registered for {target.title} on this test date.",
        "warning",
    )
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add-participant/")
async def add_walk_in(
    slug: str,
    test_date_id: int,
    request: Request,
    user_id: str = Form(default=""),
    test_id: str = Form(default=""),
    csrf_token: str = Form(default=""),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    participant = None
    if user_id.strip().isdigit():
        course_user = (
            db.query(CourseUser)
            .filter(
                CourseUser.user_id == int(user_id),
                CourseUser.course_id == ctx.course.id,
                CourseUser.is_participant == True,  # noqa: E712
            )
            .first()
        )
        if course_user is not None:
            participant = course_user.user
    if participant is None:
        raise HTTPException(status_code=404)

    back = f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"

    target = _resolve_target_test(
        db, ctx.course, participant.id, test_id, back, request, participant
    )
    if isinstance(target, RedirectResponse):
        return target

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == participant.id,
            TestRegistration.test_id == target.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing is not None:
        return _refuse_duplicate(back, request, participant, target)

    reg = TestRegistration(
        user_id=participant.id,
        test_id=target.id,
        test_date_id=test_date_id,
    )
    db.add(reg)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "TEST_REGISTER_INSTRUCTOR", "test_registration", reg.id)

    redirect = RedirectResponse(url=back, status_code=303)
    add_flash(
        redirect,
        request,
        f"Registered {_display_name(participant)} for {target.title}.",
        "success",
    )
    return redirect


@router.post(
    "/{slug}/instructor/test-dates/{test_date_id}/results/{registration_id}/change-test/"
)
async def change_registration_test(
    slug: str,
    test_date_id: int,
    registration_id: int,
    request: Request,
    test_id: str = Form(default=""),
    csrf_token: str = Form(default=""),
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
        raise HTTPException(status_code=404)

    participant = reg.user
    back = f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"

    target = _resolve_target_test(
        db, ctx.course, participant.id, test_id, back, request, participant
    )
    if isinstance(target, RedirectResponse):
        return target

    # Refused both when the registration already holds that test and when the
    # participant has a different registration for it on this date — either way
    # the target already exists, so nothing is changed.
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == participant.id,
            TestRegistration.test_id == target.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing is not None:
        return _refuse_duplicate(back, request, participant, target)

    # Only the test changes — score, pass/fail, attendance and notes on this
    # registration are left intact.
    reg.test_id = target.id
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "TEST_CHANGE_TEST", "test_registration", reg.id)

    redirect = RedirectResponse(url=back, status_code=303)
    add_flash(
        redirect,
        request,
        f"Moved {_display_name(participant)}'s registration to {target.title}.",
        "success",
    )
    return redirect
