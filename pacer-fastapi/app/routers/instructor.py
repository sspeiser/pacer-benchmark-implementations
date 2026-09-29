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
from app.services.progress import ProgressCalculator, TestStatus, UnitStatus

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


# ---- Course runs: identity, list, create, edit ----

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
RUN_STATUS_LABELS: dict[str, str] = {"active": "Active", "completed": "Completed", "demo": "Demo"}
STUDY_PROGRAMS: list[str] = ["BIF", "BWI"]
COURSE_LEVELS: list[str] = ["PRO-1", "PRO-2"]
NEEDS_REVIEW = "Needs review"


def _instructor_candidates(
    db: Session,
    course: Course,
    extra: User | None = None,
) -> list[User]:
    """Every staff user together with every instructor of the course."""
    staff = db.query(User).filter(User.is_staff.is_(True)).all()
    instructor_ids = {
        row[0]
        for row in db.query(CourseUser.user_id)
        .filter(CourseUser.course_id == course.id, CourseUser.is_instructor.is_(True))
    }
    instructor_users = (
        db.query(User).filter(User.id.in_(instructor_ids)).all() if instructor_ids else []
    )
    merged: dict[int, User] = {}
    for user in [*staff, *instructor_users]:
        merged.setdefault(user.id, user)
    if extra is not None:
        merged.setdefault(extra.id, extra)
    return sorted(merged.values(), key=lambda u: (u.username.lower(), u.id))


def _parse_excluded_weeks(raw: str) -> str:
    weeks: list[int] = []
    for part in re.split(r"[,\s]+", (raw or "").strip()):
        if not part:
            continue
        try:
            n = int(part)
        except ValueError:
            continue
        if 1 <= n <= 100 and n not in weeks:
            weeks.append(n)
    return json.dumps(weeks)


def _run_fields_from_form(db: Session, course: Course, form: dict[str, str]) -> tuple[dict | None, list[str]]:
    """Validate the create/edit form; returns (fields, errors)."""
    errors: list[str] = []

    title = (form.get("title", "") or "").strip()

    status = (form.get("status", "") or "").strip().lower()
    if status not in RUN_STATUS_LABELS:
        errors.append("Status must be one of Active, Completed or Demo.")
        status = "active"

    semester = (form.get("semester", "") or "").strip()
    # A Demo run is exempt from the semester format rule (Requirement 7).
    if status != "demo" and semester and not SEMESTER_RE.match(semester):
        errors.append("Semester must look like 2026-WS or 2026-SS.")

    study_program = form.get("study_program", "") or ""
    if study_program and study_program not in STUDY_PROGRAMS:
        errors.append("Study program must be one of BIF, BWI.")
        study_program = ""

    course_level = form.get("course_level", "") or ""
    if course_level and course_level not in COURSE_LEVELS:
        errors.append("Course level must be one of PRO-1, PRO-2.")
        course_level = ""

    instructor_raw = (form.get("instructor", "") or "").strip()
    instructor_id: int | None = None
    if instructor_raw:
        try:
            candidate_id = int(instructor_raw)
        except ValueError:
            candidate_id = None
        if candidate_id is not None and db.get(User, candidate_id) is not None:
            instructor_id = candidate_id
        else:
            errors.append("Instructor is not a valid selection.")

    start_date: date | None = None
    end_date: date | None = None
    date_ok = True
    for field, target in (("start_date", "start_date"), ("end_date", "end_date")):
        raw = (form.get(field, "") or "").strip()
        if not raw:
            errors.append("Start date and end date are required.")
            date_ok = False
            break
        try:
            parsed = date.fromisoformat(raw)
        except ValueError:
            errors.append("Invalid date; use YYYY-MM-DD.")
            date_ok = False
            break
        if target == "start_date":
            start_date = parsed
        else:
            end_date = parsed

    if date_ok and start_date is not None and end_date is not None and end_date < start_date:
        errors.append("End date must be after the start date.")

    try:
        weeks = int(form.get("weeks") or 12)
    except ValueError:
        errors.append("Weeks must be a whole number.")
        weeks = 12
    if weeks < 1:
        errors.append("Weeks must be at least 1.")
        weeks = 12

    try:
        test_date_count = int(form.get("test_date_count") or 6)
    except ValueError:
        errors.append("Test date count must be a whole number.")
        test_date_count = 6

    if errors:
        return None, errors

    return (
        {
            "title": title,
            "semester": semester or None,
            "study_program": study_program or None,
            "course_level": course_level or None,
            "instructor_id": instructor_id,
            "status": status,
            "start_date": start_date,
            "end_date": end_date,
            "weeks": weeks,
            "excluded_weeks": _parse_excluded_weeks(form.get("excluded_weeks", "") or ""),
            "test_date_count": test_date_count,
        },
        errors,
    )


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    if status not in list(RUN_STATUS_LABELS) + ["all"]:
        status = "all"
    if scope not in ("my", "all"):
        scope = "all"

    runs = (
        db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).all()
    )
    # Status filter
    if status != "all":
        runs = [r for r in runs if r.status == status]
    # Scope: "my" narrows to runs assigned to the current user
    if scope == "my":
        runs = [r for r in runs if r.instructor_id == current_user.id]

    # Sort: semester descending (unset last), then study program,
    # then course level (both ascending).
    runs.sort(
        key=lambda r: (r.study_program or NEEDS_REVIEW, r.course_level or NEEDS_REVIEW)
    )
    runs.sort(key=lambda r: r.semester or "", reverse=True)

    base.update(
        {
            "course_runs": runs,
            "status_labels": RUN_STATUS_LABELS,
            "current_status": status,
            "current_scope": scope,
            "needs_review": NEEDS_REVIEW,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _form_ctx(
        request, ctx, current_user, db,
        heading="Create course run",
        form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/new/",
        values=_empty_run_values(),
        errors=[],
        selected_status="active",
    )
    return _templates().TemplateResponse(request, "courses/courserun_form.html", base)


def _empty_run_values() -> dict[str, str]:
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


def _form_ctx(
    request: Request,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    *,
    heading: str,
    form_action: str,
    values: dict[str, str],
    errors: list[str],
    selected_status: str,
    extra_candidate: User | None = None,
) -> dict:
    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "csrf_token": get_csrf_token(request),
        "heading": heading,
        "form_action": form_action,
        "values": values,
        "candidates": _instructor_candidates(db, ctx.course, extra=extra_candidate),
        "status_labels": RUN_STATUS_LABELS,
        "study_programs": STUDY_PROGRAMS,
        "course_levels": COURSE_LEVELS,
        "selected_status": (selected_status or "").strip().lower(),
        "errors": errors,
        "course_run": None,
    }


@router.post("/{slug}/instructor/courseruns/new/")
async def create_course_run_post(
    slug: str,
    request: Request,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(default=""),
    end_date: str = Form(default=""),
    weeks: str = Form(default="12"),
    excluded_weeks: str = Form(default=""),
    test_date_count: str = Form(default="6"),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    form_values = {
        "title": title,
        "semester": semester,
        "study_program": study_program,
        "course_level": course_level,
        "instructor": instructor,
        "status": status,
        "start_date": start_date,
        "end_date": end_date,
        "weeks": weeks,
        "excluded_weeks": excluded_weeks,
        "test_date_count": test_date_count,
    }
    fields, errors = _run_fields_from_form(db, ctx.course, form_values)
    if errors:
        base = _form_ctx(
            request, ctx, current_user, db,
            heading="Create course run",
            form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/new/",
            values=form_values,
            errors=errors,
            selected_status=(status or "").strip().lower(),
        )
        return _templates().TemplateResponse(request, "courses/courserun_form.html", base)

    assert fields is not None
    run = CourseRun(course_id=ctx.course.id, **fields)
    db.add(run)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_CREATE", "course_run", run.id)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    values = {
        "title": course_run.title,
        "semester": course_run.semester or "",
        "study_program": course_run.study_program or "",
        "course_level": course_run.course_level or "",
        "instructor": str(course_run.instructor_id or ""),
        "status": course_run.status or "active",
        "start_date": course_run.start_date.isoformat(),
        "end_date": course_run.end_date.isoformat(),
        "weeks": str(course_run.weeks),
        "excluded_weeks": ", ".join(str(w) for w in excluded),
        "test_date_count": str(course_run.test_date_count),
    }

    base = _form_ctx(
        request, ctx, current_user, db,
        heading="Edit course run",
        form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/{course_run_id}/edit/",
        values=values,
        errors=[],
        selected_status=values["status"],
        extra_candidate=course_run.instructor,
    )
    return _templates().TemplateResponse(request, "courses/courserun_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_course_run_post(
    slug: str,
    request: Request,
    course_run_id: int,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(default=""),
    end_date: str = Form(default=""),
    weeks: str = Form(default="12"),
    excluded_weeks: str = Form(default=""),
    test_date_count: str = Form(default="6"),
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

    form_values = {
        "title": title,
        "semester": semester,
        "study_program": study_program,
        "course_level": course_level,
        "instructor": instructor,
        "status": status,
        "start_date": start_date,
        "end_date": end_date,
        "weeks": weeks,
        "excluded_weeks": excluded_weeks,
        "test_date_count": test_date_count,
    }
    fields, errors = _run_fields_from_form(db, ctx.course, form_values)
    if errors:
        base = _form_ctx(
            request, ctx, current_user, db,
            heading="Edit course run",
            form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/{course_run_id}/edit/",
            values=form_values,
            errors=errors,
            selected_status=(status or "").strip().lower(),
            extra_candidate=course_run.instructor,
        )
        return _templates().TemplateResponse(request, "courses/courserun_form.html", base)

    assert fields is not None
    for key, value in fields.items():
        setattr(course_run, key, value)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_UPDATE", "course_run", course_run.id)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Test dates (per run) ----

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

    base.update(
        {
            "course_run": course_run,
            "existing_dates": existing_dates,
            "tests": ctx.course.tests,
        }
    )
    return _templates().TemplateResponse(
        request, "courses/course_run_test_dates.html", base
    )


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/generate")
async def generate_test_dates(
    slug: str,
    request: Request,
    course_run_id: int,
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

    for _i in range(number_of_tests):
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


# ---- Course run: overview and enrollments ----

def _get_course_run(db: Session, course: Course, course_run_id: int) -> CourseRun:
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != course.id:
        raise HTTPException(status_code=404)
    return course_run


def _run_participant_row(calc: ProgressCalculator, db: Session, user_id: int) -> dict:
    """Per-participant figures for a run's overview.

    Same figures as the course-wide overview, plus failed count and the
    participant's next unit / next test.
    """
    user = db.get(User, user_id)
    assert user is not None
    unit_infos = calc.get_unit_progress_for_user(user_id)
    test_infos = calc.get_test_progress_for_user(user_id)

    completed_units = sum(
        1 for ui in unit_infos
        if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
    )
    passed_tests = sum(
        1 for ti in test_infos
        if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
    )
    failed_tests = sum(1 for ti in test_infos if ti.status == TestStatus.FAILED)
    overdue_units = sum(
        1 for ui in unit_infos
        if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
    )
    overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)
    next_unit = next(
        (ui.unit for ui in unit_infos
         if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)),
        None,
    )
    next_test = next(
        (ti.test for ti in test_infos
         if ti.status not in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)),
        None,
    )

    if overdue_units >= 4 or overdue_tests >= 2:
        status_label, status_class = "At risk", "status-red"
    elif overdue_units >= 2 or overdue_tests >= 1:
        status_label, status_class = "Behind", "status-yellow"
    else:
        status_label, status_class = "On track", "status-green"

    return {
        "user_id": user_id,
        "full_name": user.full_name,
        "username": user.username,
        "email": user.email,
        "completed_units": completed_units,
        "total_units": len(unit_infos),
        "passed_tests": passed_tests,
        "total_tests": len(test_infos),
        "failed_tests": failed_tests,
        "next_unit": next_unit,
        "next_test": next_test,
        "status_label": status_label,
        "status_class": status_class,
    }


@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/")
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
    course_run = _get_course_run(db, ctx.course, course_run_id)

    calc = ProgressCalculator(db, ctx.course)
    enrolled_user_ids = sorted({e.user_id for e in course_run.enrollments})
    rows = [_run_participant_row(calc, db, user_id) for user_id in enrolled_user_ids]
    rows.sort(key=lambda r: (r["username"].lower(), r["user_id"]))

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["Name", "Email", "Units", "Tests", "Failed", "Next unit", "Next test", "Status"]
        )
        for r in rows:
            writer.writerow(
                [
                    r["full_name"],
                    r["email"],
                    f"{r['completed_units']} / {r['total_units']}",
                    f"{r['passed_tests']} / {r['total_tests']}",
                    r["failed_tests"],
                    r["next_unit"].title if r["next_unit"] else "",
                    r["next_test"].title if r["next_test"] else "",
                    r["status_label"],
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
            "participants": rows,
            "status_labels": RUN_STATUS_LABELS,
            "needs_review": NEEDS_REVIEW,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
def course_run_enrollments(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = _get_course_run(db, ctx.course, course_run_id)

    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .order_by(CourseRunEnrollment.enrolled_at, CourseRunEnrollment.id)
        .all()
    )
    course_users_by_user_id = {cu.user_id: cu for cu in ctx.course.course_users}
    # Per-participant rows: the enrollment plus the participant's course user
    # (the form-control contract keys on the course-user id)
    enrollment_rows = [
        {"enrollment": e, "course_user": course_users_by_user_id.get(e.user_id)}
        for e in enrollments
    ]

    enrolled_course_user_ids = {
        row["course_user"].id for row in enrollment_rows if row["course_user"] is not None
    }

    candidates = [
        cu
        for cu in (
            db.query(CourseUser)
            .filter(
                CourseUser.course_id == ctx.course.id,
                CourseUser.is_participant == True,  # noqa: E712
            )
            .order_by(CourseUser.granted_at, CourseUser.id)
            .all()
        )
        if cu.id not in enrolled_course_user_ids
    ]

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollment_rows": enrollment_rows,
            "candidates": candidates,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/enroll/")
async def enroll_in_course_run(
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

    course_run = _get_course_run(db, ctx.course, course_run_id)
    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    user = course_user.user

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == user.id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if not existing:
        existing_count = (
            db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user.id,
                CourseRun.course_id == ctx.course.id,
            )
            .count()
        )
        db.add(CourseRunEnrollment(user_id=user.id, course_run_id=course_run_id, sequence=existing_count + 1))
        db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=303
    )
    add_flash(redirect, request, f"Enrolled {user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{course_user_id}/remove/")
async def remove_from_course_run(
    slug: str,
    course_run_id: int,
    course_user_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = _get_course_run(db, ctx.course, course_run_id)
    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    user = course_user.user
    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == user.id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if enrollment:
        db.delete(enrollment)
        db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=303
    )
    add_flash(redirect, request, f"Removed {user.username} from {course_run.title}.", "success")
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
    writer.writerow(["Name", "Email", "Test", "Registered At", "Percentage"])
    for reg in registrations:
        percentage = reg.result.percentage if reg.result else None
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                "" if percentage is None else percentage,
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

    errors: list[str] = []

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage_str = str(form.get(percentage_key, "") or "")
        passed_str = str(form.get(passed_key, "") or "")
        notes = str(form.get(notes_key, "") or "")

        percentage: float | None = None
        if percentage_str.strip():
            try:
                percentage = float(percentage_str)
            except ValueError:
                errors.append(f"Score for {reg.user.full_name} is not a valid number and was not saved.")
                continue
            if not 0.0 <= percentage <= 100.0:
                errors.append(
                    f"Score for {reg.user.full_name} must be between 0 and 100 and was not saved."
                )
                continue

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

    if errors:
        db.rollback()
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        for message in errors:
            add_flash(redirect, request, message, "error")
        return redirect

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect
