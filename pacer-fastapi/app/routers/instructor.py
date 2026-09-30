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
from app.deps import CourseContext, get_current_user, require_course_access, require_instructor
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
from app.services.tests import get_next_not_passed_test

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


MANAGE_ONLY_MESSAGE = "Only instructors can change enrollments."


def _can_manage(ctx: CourseContext, current_user: User) -> bool:
    """Instructors of the course (and staff users) may change runs and enrollments."""
    return ctx.is_instructor or current_user.is_staff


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
        "can_manage": _can_manage(ctx, current_user),
        "my_active_runs": my_active_runs,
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
    ctx: CourseContext = Depends(require_course_access),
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
            # Enrolled count excludes staff-role users (Requirement 6).
            "enrolled_counts": {
                run.id: sum(1 for e in run.enrollments if not e.user.is_staff) for run in runs
            },
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_access),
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
        "can_manage": _can_manage(ctx, current_user),
        "course_run": None,
        "my_active_runs": (
            db.query(CourseRun)
            .filter(
                CourseRun.course_id == ctx.course.id,
                CourseRun.status == "active",
                CourseRun.instructor_id == current_user.id,
            )
            .order_by(CourseRun.start_date)
            .all()
        ),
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
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/", status_code=303
        )
        add_flash(redirect, request, MANAGE_ONLY_MESSAGE, "error")
        return redirect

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
    ctx: CourseContext = Depends(require_course_access),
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
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/", status_code=303
        )
        add_flash(redirect, request, MANAGE_ONLY_MESSAGE, "error")
        return redirect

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
    ctx: CourseContext = Depends(require_course_access),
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
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=303
        )
        add_flash(redirect, request, MANAGE_ONLY_MESSAGE, "error")
        return redirect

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
    ctx: CourseContext = Depends(require_course_access),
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


# ---- Course run overview (per-run participant roster) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
def course_run_overview(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    format: str = "html",
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_run_overview(course_run)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["Name", "Email", "Course runs", "Units", "Tests", "Failed", "Next unit", "Next test", "Status"]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.email,
                    p.course_runs,
                    f"{p.completed_units} / {p.total_units}",
                    f"{p.passed_tests} / {p.total_tests}",
                    p.failed_tests,
                    p.next_unit.title if p.next_unit else "",
                    p.next_test.title if p.next_test else "",
                    p.status_label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={course_run.title}.csv"},
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "needs_review": NEEDS_REVIEW,
            "status_labels": RUN_STATUS_LABELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Course run enrollments (per-run roster management) ----

def _run_enrollment(
    db: Session, course_run: CourseRun, user_id: int
) -> CourseRunEnrollment | None:
    return (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == course_run.id,
            CourseRunEnrollment.user_id == user_id,
        )
        .first()
    )


@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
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

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    all_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.start_date)
        .all()
    )
    enrolled_course_users = _enrolled_course_users(db, course_run)
    enrolled_run_ids_by_user: dict[int, list[int]] = {cu.user_id: [] for cu in enrolled_course_users}
    if all_runs:
        course_enrollments = (
            db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id.in_([r.id for r in all_runs]))
            .all()
        )
    else:
        course_enrollments = []
    for e in course_enrollments:
        if e.user_id in enrolled_run_ids_by_user:
            enrolled_run_ids_by_user[e.user_id].append(e.course_run_id)
    base.update(
        {
            "course_run": course_run,
            "enrolled_course_users": enrolled_course_users,
            "enrollable_candidates": _enrollable_course_users(db, ctx.course, course_run),
            "all_runs": all_runs,
            "enrolled_run_ids_by_user": enrolled_run_ids_by_user,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


def _enrolled_course_users(db: Session, course_run: CourseRun) -> list[CourseUser]:
    """The course-user records of everyone enrolled in this run."""
    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run.id)
        .order_by(CourseRunEnrollment.enrolled_at)
        .all()
    )
    user_ids = [e.user_id for e in enrollments]
    if not user_ids:
        return []
    course_users = db.query(CourseUser).filter(CourseUser.user_id.in_(user_ids)).all()
    by_user_id = {cu.user_id: cu for cu in course_users}
    return [by_user_id[uid] for uid in user_ids if uid in by_user_id]


def _enrollable_course_users(
    db: Session, course: Course, course_run: CourseRun
) -> list[CourseUser]:
    """Course participants who are not yet enrolled in this run."""
    course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == course.id,
            CourseUser.is_participant.is_(True),
        )
        .order_by(CourseUser.granted_at)
        .all()
    )
    enrolled_ids = {
        e.user_id
        for e in db.query(CourseRunEnrollment).filter(
            CourseRunEnrollment.course_run_id == course_run.id
        )
    }
    return [cu for cu in course_users if cu.user_id not in enrolled_ids]


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/enroll/")
async def course_run_enroll_participant(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage(ctx, current_user):
        back_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(redirect, request, MANAGE_ONLY_MESSAGE, "error")
        return redirect

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if (
        not course_user
        or course_user.course_id != ctx.course.id
        or not course_user.is_participant
    ):
        raise HTTPException(status_code=404)

    back_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    if _run_enrollment(db, course_run, course_user.user_id) is not None:
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(
            redirect, request,
            f"{course_user.user.username} is already enrolled in this run.", "error",
        )
        return redirect

    sequence = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run.id)
        .count()
    ) + 1
    db.add(
        CourseRunEnrollment(
            user_id=course_user.user_id,
            course_run_id=course_run.id,
            sequence=sequence,
        )
    )
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_ENROLL", "course_run", course_run.id)
    db.commit()

    redirect = RedirectResponse(url=back_url, status_code=303)
    add_flash(
        redirect, request,
        f"Enrolled {course_user.user.username} in {course_run.title}.", "success",
    )
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{course_user_id}/remove/")
async def course_run_remove_participant(
    slug: str,
    course_run_id: int,
    course_user_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage(ctx, current_user):
        back_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(redirect, request, MANAGE_ONLY_MESSAGE, "error")
        return redirect

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = _run_enrollment(db, course_run, course_user.user_id)
    if enrollment is None:
        back_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(
            redirect, request,
            f"{course_user.user.username} is not enrolled in this run.", "error",
        )
        return redirect

    db.delete(enrollment)
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_UNENROLL", "course_run", course_run.id)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=303
    )
    add_flash(
        redirect, request,
        f"Removed {course_user.user.username} from {course_run.title}.", "success",
    )
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{course_user_id}/move/")
async def course_run_move_participant(
    slug: str,
    course_run_id: int,
    course_user_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _can_manage(ctx, current_user):
        back_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(redirect, request, MANAGE_ONLY_MESSAGE, "error")
        return redirect

    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    source_run = db.get(CourseRun, course_run_id)
    if not source_run or source_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    back_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(redirect, request, "Target run is not a valid selection.", "error")
        return redirect

    source_enrollment = _run_enrollment(db, source_run, course_user.user_id)
    if source_enrollment is None:
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(
            redirect, request,
            f"{course_user.user.username} is not enrolled in this run.", "error",
        )
        return redirect

    if _run_enrollment(db, target_run, course_user.user_id) is not None:
        redirect = RedirectResponse(url=back_url, status_code=303)
        add_flash(
            redirect, request,
            f"{course_user.user.username} is already enrolled in {target_run.title}.", "error",
        )
        return redirect

    # Moving keeps every recorded test result intact: results live on the
    # registrations and are not touched here (Requirement 3).
    db.delete(source_enrollment)
    sequence = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == target_run.id)
        .count()
    ) + 1
    db.add(
        CourseRunEnrollment(
            user_id=course_user.user_id,
            course_run_id=target_run.id,
            sequence=sequence,
        )
    )
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_MOVE", "course_run", target_run.id)
    db.commit()

    redirect = RedirectResponse(url=back_url, status_code=303)
    add_flash(
        redirect, request,
        f"Moved {course_user.user.username} to {target_run.title}.", "success",
    )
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

def _user_label(user: User) -> str:
    """The identifying name of a participant (username, else email fallback)."""
    return user.username or user.full_name


def _course_participants(db: Session, course: Course) -> list[User]:
    return (
        db.query(User)
        .join(CourseUser, CourseUser.user_id == User.id)
        .filter(
            CourseUser.course_id == course.id,
            CourseUser.is_participant.is_(True),
        )
        .order_by(User.username)
        .all()
    )


def _participant_options(
    db: Session, course: Course
) -> list[dict]:
    options: list[dict] = []
    for user in _course_participants(db, course):
        next_test = get_next_not_passed_test(db, course, user.id)
        options.append(
            {
                "id": user.id,
                "label": _user_label(user),
                "next_test_id": next_test.id if next_test else "",
            }
        )
    return options


def _build_result_rows(
    db: Session, course: Course, registrations: list[TestRegistration]
) -> list[dict]:
    next_cache: dict[int, Test | None] = {}

    def _next_test_for(user_id: int) -> Test | None:
        if user_id not in next_cache:
            next_cache[user_id] = get_next_not_passed_test(db, course, user_id)
        return next_cache[user_id]

    rows: list[dict] = []
    for reg in registrations:
        next_test = _next_test_for(reg.user_id)
        rows.append(
            {
                "reg": reg,
                "label": _user_label(reg.user) if reg.user else f"#{reg.user_id}",
                # The "change test" select defaults to the participant's next
                # not-yet-passed test, or to the registration's current test if
                # the participant has no such default.
                "default_test_id": (next_test if next_test else reg.test).id,
            }
        )
    return rows


def _add_default_test_id(db: Session, course: Course) -> int | None:
    """Default test selection for the add-participant form's first participant."""
    participants = _course_participants(db, course)
    if not participants:
        return None
    next_test = get_next_not_passed_test(db, course, participants[0].id)
    return next_test.id if next_test else None


def _resolve_correction_test(
    db: Session, course: Course, user: User, test_id_raw: str
) -> Test | None:
    """Resolve the requested test, falling back to the participant's
    next not-yet-passed test when no test was chosen explicitly."""
    raw = test_id_raw.strip()
    if raw:
        try:
            candidate_id = int(raw)
        except ValueError:
            candidate_id = None
        if candidate_id is not None:
            test = db.get(Test, candidate_id)
            if test is not None and test.course_id == course.id:
                return test
    return get_next_not_passed_test(db, course, user.id)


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
    base.update(
        {
            "test_date": test_date,
            "registrations": _build_result_rows(db, ctx.course, registrations),
            "participants": _participant_options(db, ctx.course),
            "tests": ctx.course.tests,
            "add_default_test_id": _add_default_test_id(db, ctx.course),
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


# ---- Corrections: add a walk-in, change a registration's test ----
#
# These reconcile the record with what actually happened on exam day (or
# afterwards). They never create or change a score or a pass/fail decision,
# and they are not blocked by a registration deadline or by the test date
# being in the past.


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add-participant/")
async def add_walk_in_participant(
    slug: str,
    test_date_id: int,
    request: Request,
    csrf_token: str = Form(...),
    user_id: str = Form(""),
    test_id: str = Form(""),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )

    user: User | None = None
    if user_id.strip().isdigit():
        user = db.get(User, int(user_id))
    if user is None or not user.is_active:
        add_flash(redirect, request, "Choose a participant to add.", "error")
        return redirect

    course_user = (
        db.query(CourseUser)
        .filter(CourseUser.user_id == user.id, CourseUser.course_id == ctx.course.id)
        .first()
    )
    if course_user is None or not course_user.is_participant:
        add_flash(
            redirect, request, f"{_user_label(user)} is not a participant of this course.", "error"
        )
        return redirect

    # A walk-in is always registered on this test date, for the chosen test —
    # or, when no test was chosen, for the participant's next not-yet-passed
    # test.
    test = _resolve_correction_test(db, ctx.course, user, test_id)
    if test is None:
        add_flash(
            redirect, request, f"Choose a test to register {_user_label(user)} for.", "error"
        )
        return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user.id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date.id,
        )
        .first()
    )
    if existing is not None:
        add_flash(
            redirect,
            request,
            f"{_user_label(user)} is already registered for {test.title} on this date.",
            "error",
        )
        return redirect

    registration = TestRegistration(
        user_id=user.id, test_id=test.id, test_date_id=test_date.id
    )
    db.add(registration)
    log_activity(
        db, current_user.id, ctx.course.id, "TEST_REGISTER_WALK_IN", "test_registration", test.id
    )
    add_flash(
        redirect, request, f"{_user_label(user)} has been registered for {test.title}.", "success"
    )
    return redirect


@router.post(
    "/{slug}/instructor/test-dates/{test_date_id}/results/registrations/{registration_id}/change-test/"
)
async def change_registration_test(
    slug: str,
    test_date_id: int,
    registration_id: int,
    request: Request,
    csrf_token: str = Form(...),
    test_id: str = Form(""),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    registration = db.get(TestRegistration, registration_id)
    if registration is None or registration.test_date_id != test_date.id:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )

    user = registration.user
    if user is None:
        add_flash(redirect, request, "This registration has no participant.", "error")
        return redirect

    test = _resolve_correction_test(db, ctx.course, user, test_id)
    if test is None:
        add_flash(
            redirect, request, f"Choose a new test for {_user_label(user)}'s registration.", "error"
        )
        return redirect

    if test.id == registration.test_id:
        add_flash(
            redirect,
            request,
            f"{_user_label(user)} is already registered for {test.title} on this date.",
            "error",
        )
        return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user.id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date.id,
        )
        .first()
    )
    if existing is not None and existing.id != registration.id:
        add_flash(
            redirect,
            request,
            f"{_user_label(user)} is already registered for {test.title} on this date.",
            "error",
        )
        return redirect

    # Only the test is re-pointed. Any recorded result (attendance, score,
    # pass/fail, notes) stays on this registration, untouched.
    registration.test_id = test.id
    log_activity(
        db, current_user.id, ctx.course.id, "TEST_REGISTRATION_MOVE", "test_registration", registration.id
    )
    add_flash(
        redirect, request, f"{_user_label(user)}'s registration has been moved to {test.title}.", "success"
    )
    return redirect
