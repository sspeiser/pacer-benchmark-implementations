from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_current_user, require_course_management, require_instructor
from app.models import (
    Course,
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    TestDate,
    TestRegistration,
    TestResult,
    User,
)
from app.services.course_run import (
    COURSE_LEVELS,
    COURSE_RUN_STATUSES,
    STUDY_PROGRAMS,
    semester_is_valid,
)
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

def _instructor_candidates(db: Session, course: Course, include_user_id: int | None = None) -> list[User]:
    """Every staff user together with every instructor of the course.

    A run's currently assigned instructor is always among the candidates, even
    if she is neither staff nor a course instructor.
    """
    staff_ids = {row.id for row in db.query(User.id).filter(User.is_staff == True)}  # noqa: E712
    course_instructor_ids = {
        row.user_id
        for row in db.query(CourseUser.user_id).filter(
            CourseUser.course_id == course.id,
            CourseUser.is_instructor == True,  # noqa: E712
        )
    }
    candidate_ids = staff_ids | course_instructor_ids
    if include_user_id is not None:
        candidate_ids.add(include_user_id)
    if not candidate_ids:
        return []
    return db.query(User).filter(User.id.in_(candidate_ids)).order_by(User.username).all()


def _sort_runs(runs: list[CourseRun]) -> list[CourseRun]:
    """Semester descending (unset last), then study program, then course level
    ascending (unset last)."""

    def _descending(value: str | None) -> tuple[bool, tuple[int, ...]]:
        # Negated code points sort a string descending; unset values sort last.
        return (value is None, tuple(-ord(char) for char in (value or "")))

    ordered = sorted(runs, key=lambda run: (run.course_level is None, run.course_level or ""))
    ordered = sorted(ordered, key=lambda run: (run.study_program is None, run.study_program or ""))
    return sorted(ordered, key=lambda run: _descending(run.semester))


def _run_enrollment_counts(db: Session, course_id: int) -> dict[int, int]:
    rows = (
        db.query(CourseRunEnrollment.course_run_id, func.count(CourseRunEnrollment.id))
        .join(CourseRun, CourseRunEnrollment.course_run_id == CourseRun.id)
        .filter(CourseRun.course_id == course_id)
        .group_by(CourseRunEnrollment.course_run_id)
        .all()
    )
    return {course_run_id: count for course_run_id, count in rows}


def _run_test_date_counts(db: Session, course_id: int) -> dict[int, int]:
    rows = (
        db.query(TestDate.course_run_id, func.count(TestDate.id))
        .join(CourseRun, TestDate.course_run_id == CourseRun.id)
        .filter(CourseRun.course_id == course_id)
        .group_by(TestDate.course_run_id)
        .all()
    )
    return {course_run_id: count for course_run_id, count in rows}


def _parse_excluded_weeks(raw: str) -> str:
    weeks: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            weeks.add(int(part))
        except ValueError:
            continue
    return json.dumps(sorted(weeks))


def _default_run_values() -> dict:
    return {
        "title": "",
        "semester": "",
        "study_program": "",
        "course_level": "",
        "instructor": "",
        "status": "active",
        "start_date": "",
        "end_date": "",
        "weeks": 12,
        "excluded_weeks": "",
        "test_date_count": 6,
    }


def _run_to_values(run: CourseRun) -> dict:
    try:
        excluded = json.loads(run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []
    return {
        "title": run.title,
        "semester": run.semester or "",
        "study_program": run.study_program or "",
        "course_level": run.course_level or "",
        "instructor": str(run.instructor_id) if run.instructor_id is not None else "",
        "status": run.status,
        "start_date": run.start_date.isoformat(),
        "end_date": run.end_date.isoformat(),
        "weeks": run.weeks,
        "excluded_weeks": ", ".join(str(week) for week in sorted(excluded)),
        "test_date_count": run.test_date_count,
    }


def _course_run_form_base(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    course_run: CourseRun | None,
    heading: str,
    form_action: str,
    values: dict,
) -> dict:
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "heading": heading,
            "form_action": form_action,
            "values": values,
            "instructor_candidates": _instructor_candidates(
                db, ctx.course, course_run.instructor_id if course_run else None
            ),
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "statuses": COURSE_RUN_STATUSES,
        }
    )
    return base


def _process_course_run_form(
    db: Session,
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
) -> tuple[list[str], dict | None, dict]:
    """Validate the create/edit form.

    Returns (errors, fields, values): ``fields`` is the set of course-run
    columns to write (None when validation failed); ``values`` is always a
    re-displayable form state.
    """
    errors: list[str] = []
    cleaned_title = title.strip()
    if not cleaned_title:
        errors.append("Title is required.")

    if status not in COURSE_RUN_STATUSES:
        status = "active"

    cleaned_semester = semester.strip()
    # Demo runs are exempt from the semester format rule; an empty semester
    # means "not set yet" (shown as Needs review) rather than a wrong format.
    if status != "demo" and cleaned_semester and not semester_is_valid(cleaned_semester):
        errors.append("Semester must look like 2026-WS or 2026-SS.")

    start_value: date | None = None
    try:
        start_value = date.fromisoformat(start_date.strip())
    except ValueError:
        errors.append("Start date must be a valid date (YYYY-MM-DD).")

    end_value: date | None = None
    try:
        end_value = date.fromisoformat(end_date.strip())
    except ValueError:
        errors.append("End date must be a valid date (YYYY-MM-DD).")

    instructor_id: int | None = None
    raw_instructor = instructor.strip()
    if raw_instructor:
        try:
            instructor_id = int(raw_instructor)
        except ValueError:
            instructor_id = None
        if instructor_id is not None and db.get(User, instructor_id) is None:
            errors.append("Instructor must be one of the offered users.")
            instructor_id = None

    values = {
        "title": cleaned_title,
        "semester": cleaned_semester,
        "study_program": study_program if study_program in STUDY_PROGRAMS else "",
        "course_level": course_level if course_level in COURSE_LEVELS else "",
        "instructor": str(instructor_id) if instructor_id is not None else "",
        "status": status,
        "start_date": start_date.strip(),
        "end_date": end_date.strip(),
        "weeks": weeks,
        "excluded_weeks": excluded_weeks,
        "test_date_count": test_date_count,
    }
    if errors or start_value is None or end_value is None:
        return errors, None, values

    fields = {
        "title": cleaned_title,
        "semester": cleaned_semester or None,
        "study_program": values["study_program"] or None,
        "course_level": values["course_level"] or None,
        "instructor_id": instructor_id,
        "status": status,
        "start_date": start_value,
        "end_date": end_value,
        "weeks": weeks,
        "excluded_weeks": _parse_excluded_weeks(excluded_weeks),
        "test_date_count": test_date_count,
    }
    return errors, fields, values


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    course_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.id)
        .all()
    )
    if status in COURSE_RUN_STATUSES:
        course_runs = [run for run in course_runs if run.status == status]
    if scope == "mine":
        course_runs = [run for run in course_runs if run.instructor_id == current_user.id]

    base.update(
        {
            "course_runs": _sort_runs(course_runs),
            "enrolled_counts": _run_enrollment_counts(db, ctx.course.id),
            "test_date_counts": _run_test_date_counts(db, ctx.course.id),
            "status_filter": status if status in COURSE_RUN_STATUSES or status == "all" else "all",
            "scope_filter": scope if scope in ("all", "mine") else "all",
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_list.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_form(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _course_run_form_base(
        request,
        response,
        ctx,
        current_user,
        db,
        None,
        "Create course run",
        f"/courses/{ctx.course.slug}/instructor/courseruns/new/",
        _default_run_values(),
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_course_run(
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
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    errors, fields, values = _process_course_run_form(
        db,
        title,
        semester,
        study_program,
        course_level,
        instructor,
        status,
        start_date,
        end_date,
        weeks,
        excluded_weeks,
        test_date_count,
    )
    if fields is None:
        base = _course_run_form_base(
            request,
            Response(),
            ctx,
            current_user,
            db,
            None,
            "Create course run",
            f"/courses/{slug}/instructor/courseruns/new/",
            values,
        )
        base["messages"] = [{"type": "error", "message": error} for error in errors]
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    course_run = CourseRun(course_id=ctx.course.id, **fields)
    db.add(course_run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


def _get_course_run_for_course(db: Session, course_run_id: int, course_id: int) -> CourseRun:
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != course_id:
        raise HTTPException(status_code=404)
    return course_run


@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_course_run_form(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = _get_course_run_for_course(db, course_run_id, ctx.course.id)
    base = _course_run_form_base(
        request,
        response,
        ctx,
        current_user,
        db,
        course_run,
        "Edit course run",
        f"/courses/{slug}/instructor/courseruns/{course_run.id}/edit/",
        _run_to_values(course_run),
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_course_run(
    slug: str,
    course_run_id: int,
    request: Request,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(default=""),
    end_date: str = Form(default=""),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = _get_course_run_for_course(db, course_run_id, ctx.course.id)

    errors, fields, values = _process_course_run_form(
        db,
        title,
        semester,
        study_program,
        course_level,
        instructor,
        status,
        start_date,
        end_date,
        weeks,
        excluded_weeks,
        test_date_count,
    )
    if fields is None:
        base = _course_run_form_base(
            request,
            Response(),
            ctx,
            current_user,
            db,
            course_run,
            "Edit course run",
            f"/courses/{slug}/instructor/courseruns/{course_run.id}/edit/",
            values,
        )
        base["messages"] = [{"type": "error", "message": error} for error in errors]
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    for name, value in fields.items():
        setattr(course_run, name, value)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule/", response_class=HTMLResponse)
def course_run_schedule_detail(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = _get_course_run_for_course(db, course_run_id, ctx.course.id)

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({"course_run": course_run, "excluded_weeks": excluded})
    return _templates().TemplateResponse(request, "courses/course_run_schedule.html", base)


# ---- Test dates (per-run page with generation) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = _get_course_run_for_course(db, course_run_id, ctx.course.id)

    existing_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    tests = ctx.course.tests

    base.update({"course_run": course_run, "existing_dates": existing_dates, "tests": tests})
    return _templates().TemplateResponse(request, "courses/course_run_test_dates.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/")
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
    ctx: CourseContext = Depends(require_course_management),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    _get_course_run_for_course(db, course_run_id, ctx.course.id)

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


# ---- Test date export (CSV) ----

@router.get("/{slug}/instructor/test-dates/{test_date_id}/export")
def export_test_date(
    slug: str,
    test_date_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_management),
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
    ctx: CourseContext = Depends(require_course_management),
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
    ctx: CourseContext = Depends(require_course_management),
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
