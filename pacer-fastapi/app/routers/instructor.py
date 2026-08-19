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
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import (
    CourseContext,
    get_course_context,
    get_current_user,
    require_instructor,
    require_instructor_or_staff,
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
ENROLLMENT_REJECTION_MESSAGE = "Only instructors can change enrollments."


def _is_course_participant(ctx: CourseContext) -> bool:
    return ctx.course_user is not None and bool(ctx.course_user.is_participant)


def _refuse_enrollment_change(
    ctx: CourseContext,
    current_user: User,
    redirect_url: str,
) -> RedirectResponse | None:
    """Gate a mutating enrollments route on instructor-or-staff rights.

    A course participant without those rights is sent back to the (read-only)
    enrollments page, which explains the refusal. Users with no role in the
    course at all are refused with a plain 403. Returns None when the caller
    may proceed.
    """
    if ctx.is_instructor or bool(current_user.is_staff):
        return None
    if _is_course_participant(ctx):
        return RedirectResponse(url=redirect_url, status_code=303)
    raise HTTPException(status_code=403, detail="Instructor access required")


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
VALID_RUN_STATUSES = {"active", "completed", "demo"}
STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


def _instructor_candidates(
    db: Session,
    course: Course,
    current_instructor_id: int | None = None,
) -> list[User]:
    """Every staff user of the application together with every instructor of the course."""
    candidate_ids: set[int] = set()
    staff_ids = [row[0] for row in db.query(User.id).filter(User.is_staff.is_(True)).all()]
    candidate_ids.update(staff_ids)
    course_instructor_ids = [
        row[0]
        for row in db.query(User.id)
        .join(CourseUser, CourseUser.user_id == User.id)
        .filter(CourseUser.course_id == course.id, CourseUser.is_instructor.is_(True))
        .all()
    ]
    candidate_ids.update(course_instructor_ids)
    if current_instructor_id is not None:
        candidate_ids.add(current_instructor_id)
    if not candidate_ids:
        return []
    users = db.query(User).filter(User.id.in_(candidate_ids)).all()
    return sorted(users, key=lambda u: (u.username or "", u.id))


def _run_sort_key(run: CourseRun) -> tuple[tuple[int, tuple[int, ...]], str, str]:
    # Semester descending (newest first), then study program ascending,
    # then course level ascending. Runs without a semester sort last.
    # The -ord trick gives descending order; the 0 sentinel breaks prefix
    # ties so that the longer (later) semester sorts first, too.
    if run.semester:
        semester_key = (0, tuple(-ord(c) for c in run.semester) + (0,))
    else:
        semester_key = (1, ())
    return (semester_key, run.study_program or "", run.course_level or "")


def _parse_excluded_weeks(raw: str) -> str:
    """Parse a free-form list of week numbers into the stored JSON string."""
    weeks: list[int] = []
    for part in re.split(r"[,;\s]+", raw.strip()):
        if not part:
            continue
        try:
            value = int(part)
        except ValueError:
            continue
        if value not in weeks:
            weeks.append(value)
    return json.dumps(sorted(weeks))


def _run_form_base(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
) -> dict:
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "valid_statuses": sorted(VALID_RUN_STATUSES),
        }
    )
    return base


def _run_form_values(run: CourseRun | None) -> dict:
    if run is None:
        return {
            "title": "",
            "semester": "",
            "study_program": "",
            "course_level": "",
            "instructor": "",
            "status": "active",
            "start_date": "",
            "end_date": "",
            "weeks": "12",
            "excluded_weeks": "",
            "test_date_count": "6",
        }
    excluded = []
    try:
        excluded = json.loads(run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []
    return {
        "title": run.title or "",
        "semester": run.semester or "",
        "study_program": run.study_program or "",
        "course_level": run.course_level or "",
        "instructor": str(run.instructor_id) if run.instructor_id else "",
        "status": run.status or "active",
        "start_date": run.start_date.strftime("%Y-%m-%d"),
        "end_date": run.end_date.strftime("%Y-%m-%d"),
        "weeks": str(run.weeks),
        "excluded_weeks": ",".join(str(w) for w in excluded),
        "test_date_count": str(run.test_date_count),
    }


def _validate_run_form(raw: dict) -> tuple[dict | None, str | None]:
    """Validate submitted run values. Returns (values, None) or (None, error)."""
    status = str(raw.get("status") or "").strip().lower()
    if status not in VALID_RUN_STATUSES:
        status = "active"

    semester = str(raw.get("semester") or "").strip()
    if status != "demo":
        # An empty semester means "not set yet" (surfaced as Needs review);
        # a value that is present must match the required format.
        if semester and not SEMESTER_RE.match(semester):
            return None, SEMESTER_ERROR

    try:
        start_date = date.fromisoformat(str(raw.get("start_date") or ""))
    except ValueError:
        return None, "Start date must be a valid date (YYYY-MM-DD)."
    try:
        end_date = date.fromisoformat(str(raw.get("end_date") or ""))
    except ValueError:
        return None, "End date must be a valid date (YYYY-MM-DD)."
    if end_date <= start_date:
        return None, "End date must be after the start date."

    try:
        weeks = int(raw.get("weeks") or 12)
    except (TypeError, ValueError):
        weeks = 12
    if weeks < 1:
        weeks = 1

    try:
        test_date_count = int(raw.get("test_date_count") or 6)
    except (TypeError, ValueError):
        test_date_count = 6
    if test_date_count < 0:
        test_date_count = 0

    study_program = str(raw.get("study_program") or "").strip()
    course_level = str(raw.get("course_level") or "").strip()
    instructor_raw = str(raw.get("instructor") or "").strip()
    instructor_id: int | None = None
    if instructor_raw:
        try:
            instructor_id = int(instructor_raw)
        except ValueError:
            instructor_id = None

    values = {
        "title": str(raw.get("title") or "").strip(),
        "semester": semester or None,
        "study_program": study_program or None,
        "course_level": course_level or None,
        "instructor_id": instructor_id,
        "status": status,
        "start_date": start_date,
        "end_date": end_date,
        "weeks": weeks,
        "excluded_weeks": _parse_excluded_weeks(str(raw.get("excluded_weeks") or "")),
        "test_date_count": test_date_count,
    }
    return values, None


async def _read_run_form(request: Request) -> dict:
    form = await request.form()
    return {key: form.get(key, "") for key in (
        "title", "semester", "study_program", "course_level", "instructor",
        "status", "start_date", "end_date", "weeks", "excluded_weeks", "test_date_count",
    )}


def _run_form_error(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    run: CourseRun | None,
    form: dict,
    error: str,
) -> HTMLResponse:
    base = _run_form_base(request, response, ctx, current_user, db)
    base.update(
        {
            "run": run,
            "form": form,
            "error": error,
            "candidates": _instructor_candidates(db, ctx.course, int(form["instructor"]) if form.get("instructor") else None),
            "editable": True,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    status_filter = request.query_params.get("status", "all").strip().lower()
    scope = request.query_params.get("scope", "all").strip().lower()

    runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .all()
    )
    if status_filter in VALID_RUN_STATUSES:
        runs = [r for r in runs if r.status == status_filter]
    if scope in {"my", "mine"}:
        runs = [r for r in runs if r.instructor_id == current_user.id]
    runs.sort(key=_run_sort_key)

    # Enrolled counts exclude staff-role users, and enrollments made in a Demo
    # run contribute to no count on the list.
    run_ids = [r.id for r in runs]
    rows = (
        db.query(CourseRunEnrollment.course_run_id, func.count(CourseRunEnrollment.user_id))
        .join(User, User.id == CourseRunEnrollment.user_id)
        .filter(CourseRunEnrollment.course_run_id.in_(run_ids), User.is_staff.is_(False))
        .group_by(CourseRunEnrollment.course_run_id)
        .all()
        if run_ids
        else []
    )
    enrolled_counts_raw: dict[int, int] = {
        run_id: count for run_id, count in rows
    }
    enrolled_counts = {
        run.id: (0 if run.status == "demo" else enrolled_counts_raw.get(run.id, 0))
        for run in runs
    }

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_runs": runs,
            "enrolled_counts": enrolled_counts,
            "status_filter": status_filter if status_filter in VALID_RUN_STATUSES or status_filter == "all" else "all",
            "scope": scope if scope in {"my", "mine", "all"} else "all",
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    can_manage = ctx.is_instructor or bool(current_user.is_staff)
    if not can_manage and not _is_course_participant(ctx):
        raise HTTPException(status_code=403, detail="Instructor access required")

    base = _run_form_base(request, response, ctx, current_user, db)
    base.update(
        {
            "run": None,
            "form": _run_form_values(None),
            "error": None,
            "candidates": _instructor_candidates(db, ctx.course),
            "editable": can_manage,
        }
    )
    if not can_manage:
        base["messages"].append({"type": "error", "message": ENROLLMENT_REJECTION_MESSAGE})
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_course_run_post(
    slug: str,
    request: Request,
    response: Response,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refused = _refuse_enrollment_change(ctx, current_user, f"/courses/{slug}/instructor/courseruns/new/")
    if refused is not None:
        return refused

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    raw = await _read_run_form(request)
    values, error = _validate_run_form(raw)
    if values is None:
        return _run_form_error(request, response, ctx, current_user, db, None, raw, error or "Invalid form data.")

    if values["instructor_id"] is not None and db.get(User, values["instructor_id"]) is None:
        values["instructor_id"] = None
    if not values["title"]:
        values["title"] = "Unnamed course run"

    course_run = CourseRun(course_id=ctx.course.id, **values)
    db.add(course_run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_course_run_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    can_manage = ctx.is_instructor or bool(current_user.is_staff)
    if not can_manage and not _is_course_participant(ctx):
        raise HTTPException(status_code=403, detail="Instructor access required")

    base = _run_form_base(request, response, ctx, current_user, db)
    base.update(
        {
            "run": course_run,
            "form": _run_form_values(course_run),
            "error": None,
            "candidates": _instructor_candidates(db, ctx.course, course_run.instructor_id),
            "editable": can_manage,
        }
    )
    if not can_manage:
        base["messages"].append({"type": "error", "message": ENROLLMENT_REJECTION_MESSAGE})
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_course_run_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refused = _refuse_enrollment_change(
        ctx, current_user, f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/"
    )
    if refused is not None:
        return refused

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    raw = await _read_run_form(request)
    values, error = _validate_run_form(raw)
    if values is None:
        return _run_form_error(request, response, ctx, current_user, db, course_run, raw, error or "Invalid form data.")

    if values["instructor_id"] is not None and db.get(User, values["instructor_id"]) is None:
        values["instructor_id"] = None

    title = values["title"] or course_run.title
    for field in (
        "semester", "study_program", "course_level", "instructor_id",
        "status", "start_date", "end_date", "weeks", "excluded_weeks", "test_date_count",
    ):
        setattr(course_run, field, values[field])
    course_run.title = title
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates(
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
    return _templates().TemplateResponse(request, "courses/courserun_testdates.html", base)


@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule/", response_class=HTMLResponse)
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


# ---- Run overview ----

PARTICIPANT_STATUS_LABELS = {"green": "On track", "yellow": "Behind", "red": "At risk"}


def _participant_status_label(value: str) -> str:
    return PARTICIPANT_STATUS_LABELS.get(value, "On track")


@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
def course_run_overview(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    format: str = "html",
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_run_participants(course_run)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["Name", "Email", "Pace", "Course runs", "Units", "Tests", "Failed", "Next unit", "Next test", "Status"]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.email,
                    p.pace,
                    p.course_run_count,
                    f"{p.completed_units}/{p.total_units}",
                    f"{p.passed_tests}/{p.total_tests}",
                    p.failed_tests,
                    f"{p.next_unit.running_number}. {p.next_unit.title}" if p.next_unit else "",
                    f"{p.next_test.running_number}. {p.next_test.title}" if p.next_test else "",
                    _participant_status_label(p.status.value),
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={slug}-run-{course_run_id}-overview.csv"},
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "status_labels": PARTICIPANT_STATUS_LABELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/courserun_overview.html", base)

# ---- Run enrollments ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    can_manage = ctx.is_instructor or bool(current_user.is_staff)
    if not can_manage and not _is_course_participant(ctx):
        raise HTTPException(status_code=403, detail="Instructor access required")

    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run.id)
        .order_by(CourseRunEnrollment.enrolled_at, CourseRunEnrollment.id)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    # Per participant: the runs of this course they are not enrolled in —
    # move destinations. Never the run they are being moved from, never a run
    # they already hold. Only managers can move, so only they need targets.
    move_targets: dict[int, list[CourseRun]] = {}
    if can_manage and enrollments:
        user_ids = sorted(enrolled_user_ids)
        all_runs = (
            db.query(CourseRun)
            .filter(CourseRun.course_id == ctx.course.id)
            .order_by(CourseRun.start_date, CourseRun.id)
            .all()
        )
        enrolled_pairs = {
            (pair[0], pair[1])
            for pair in db.query(CourseRunEnrollment.user_id, CourseRunEnrollment.course_run_id).filter(
                CourseRunEnrollment.user_id.in_(user_ids)
            )
        }
        move_targets = {
            uid: [r for r in all_runs if (uid, r.id) not in enrolled_pairs]
            for uid in user_ids
        }

    candidates: list[CourseUser] = []
    if can_manage:
        candidates = (
            db.query(CourseUser)
            .filter(CourseUser.course_id == ctx.course.id, CourseUser.is_participant == True)  # noqa: E712
            .order_by(CourseUser.granted_at)
            .all()
        )
        candidates = [cu for cu in candidates if cu.user_id not in enrolled_user_ids]

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "can_manage": can_manage,
            "candidates": candidates,
            "move_targets": move_targets,
        }
    )
    if not can_manage:
        base["messages"].append({"type": "error", "message": ENROLLMENT_REJECTION_MESSAGE})
    return _templates().TemplateResponse(request, "courses/courserun_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def course_run_enroll_post(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refused = _refuse_enrollment_change(
        ctx, current_user, f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    )
    if refused is not None:
        return refused

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == course_run.id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, "This participant is already enrolled in this course run.", "warning")
        return redirect

    existing_count = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRun.course_id == ctx.course.id,
        )
        .count()
    )
    db.add(
        CourseRunEnrollment(
            user_id=course_user.user_id,
            course_run_id=course_run.id,
            sequence=existing_count + 1,
        )
    )
    db.commit()

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{user_id}/remove")
async def course_run_remove_post(
    slug: str,
    course_run_id: int,
    user_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refused = _refuse_enrollment_change(
        ctx, current_user, f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    )
    if refused is not None:
        return refused

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    participant = db.get(User, user_id)
    if participant is None:
        raise HTTPException(status_code=404)

    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == participant.id,
            CourseRunEnrollment.course_run_id == course_run.id,
        )
        .first()
    )
    if not enrollment:
        raise HTTPException(status_code=404)

    username = participant.username
    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{user_id}/move")
async def course_run_move_post(
    slug: str,
    course_run_id: int,
    user_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refused = _refuse_enrollment_change(
        ctx, current_user, f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    )
    if refused is not None:
        return refused

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    participant = db.get(User, user_id)
    if participant is None:
        raise HTTPException(status_code=404)

    redirect_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"

    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == participant.id,
            CourseRunEnrollment.course_run_id == course_run.id,
        )
        .first()
    )
    if not enrollment:
        raise HTTPException(status_code=404)

    # Never enrolled in the same run twice.
    already_in_target = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == participant.id,
            CourseRunEnrollment.course_run_id == target_run.id,
        )
        .first()
    )
    if already_in_target:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, "This participant is already enrolled in that course run.", "warning")
        return redirect

    # Moving swaps the enrollment; every previously recorded test result stays
    # attached to its test date, so the participant's aggregated progress is
    # unchanged.
    db.delete(enrollment)
    sequence = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.user_id == participant.id)
        .order_by(CourseRunEnrollment.sequence.desc())
        .first()
    )
    db.add(
        CourseRunEnrollment(
            user_id=participant.id,
            course_run_id=target_run.id,
            sequence=sequence.sequence + 1 if sequence else 1,
        )
    )
    db.commit()

    log_activity(
        db,
        current_user.id,
        ctx.course.id,
        "course_run_move",
        "course_run",
        target_run.id,
        json.dumps({"username": participant.username, "from_run": course_run.title, "to_run": target_run.title}),
    )

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, f"Moved {participant.username} to {target_run.title}.", "success")
    return redirect


# ---- Test date generation ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/", response_class=HTMLResponse)
def create_test_dates_get(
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
    writer.writerow(["Name", "Email", "Test", "Registered At"])
    for reg in registrations:
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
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

    # Parse and validate all scores before touching anything, so that a
    # rejected value is never silently saved or clamped.
    parsed_scores: dict[int, float | None] = {}
    errors: list[str] = []
    for reg in registrations:
        score_str = str(form.get(f"score_{reg.id}", "") or "").strip()
        if not score_str:
            parsed_scores[reg.id] = None
            continue
        try:
            value = float(score_str)
        except ValueError:
            errors.append(f"{reg.user.full_name}: '{score_str}' is not a valid number")
            continue
        if value < 0 or value > 100:
            errors.append(f"{reg.user.full_name}: {score_str} is outside the 0-100 range")
            continue
        parsed_scores[reg.id] = value

    if errors:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, "Not saved: " + "; ".join(errors), "error")
        return redirect

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))
        score = parsed_scores[reg.id]

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        if reg.result:
            reg.result.attended = attended
            reg.result.percentage = score
            reg.result.passed = passed
            reg.result.notes = notes
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
        else:
            result = TestResult(
                test_registration_id=reg.id,
                attended=attended,
                percentage=score,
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
