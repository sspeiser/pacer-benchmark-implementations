from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import (
    ONLY_INSTRUCTORS_MESSAGE,
    CourseContext,
    get_course_context,
    get_current_user,
    require_enrollment_manager,
    require_instructor,
    require_run_manager,
    require_run_viewer,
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
    Unit,
    UnitProgress,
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

RUN_STATUSES = ("active", "completed", "demo")
RUN_STATUS_LABELS = {"active": "Active", "completed": "Completed", "demo": "Demo"}
RUN_STATUS_BADGES = {"active": "status-green", "completed": "status-grey", "demo": "status-blue"}
STUDY_PROGRAMS = ("BIF", "BWI")
COURSE_LEVELS = ("PRO-1", "PRO-2")
SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_FORMAT_ERROR = "Semester must look like 2026-WS or 2026-SS."


def _instructor_candidates(db: Session, course: Course, assigned: User | None = None) -> list[User]:
    """Every staff user plus every instructor of the course (plus the currently
    assigned instructor, so an existing assignment is always selectable)."""
    staff = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    course_instructors = (
        db.query(User)
        .join(CourseUser, CourseUser.user_id == User.id)
        .filter(CourseUser.course_id == course.id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    candidates = {u.id: u for u in [*staff, *course_instructors]}
    if assigned is not None:
        candidates.setdefault(assigned.id, assigned)
    return sorted(candidates.values(), key=lambda u: u.username.lower())


def _run_form_base(
    base: dict,
    db: Session,
    course: Course,
    heading: str,
    form_action: str,
    form: dict,
    assigned: User | None = None,
) -> dict:
    base.update(
        {
            "heading": heading,
            "form_action": form_action,
            "form": form,
            "instructor_candidates": _instructor_candidates(db, course, assigned),
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "run_statuses": RUN_STATUSES,
            "status_labels": RUN_STATUS_LABELS,
        }
    )
    return base


def _clean_run_form(db: Session, form: dict) -> tuple[dict, str | None]:
    """Validate raw form values; return (cleaned values, error message)."""
    status = form["status"] if form["status"] in RUN_STATUSES else "active"
    semester = form["semester"].strip()
    # An unset semester is a legal Needs-review state; the format rule applies
    # to an entered semester on any non-Demo run.
    if status != "demo" and semester and not SEMESTER_RE.match(semester):
        return {}, SEMESTER_FORMAT_ERROR

    instructor_user: User | None = None
    if form["instructor"].strip().isdigit():
        instructor_user = db.get(User, int(form["instructor"].strip()))

    try:
        start = datetime.strptime(form["start_date"], "%Y-%m-%d").date()
        end = datetime.strptime(form["end_date"], "%Y-%m-%d").date()
    except ValueError:
        return {}, "Please enter a valid start date and end date."

    excluded: list[int] = []
    for part in form["excluded_weeks"].replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            excluded.append(int(part))
        except ValueError:
            return {}, "Excluded weeks must be a comma-separated list of week numbers."

    return {
        "title": form["title"].strip(),
        "semester": semester or None,
        "study_program": form["study_program"] if form["study_program"] in STUDY_PROGRAMS else None,
        "course_level": form["course_level"] if form["course_level"] in COURSE_LEVELS else None,
        "instructor_id": instructor_user.id if instructor_user else None,
        "status": status,
        "start_date": start,
        "end_date": end,
        "weeks": form["weeks"],
        "excluded_weeks": json.dumps(excluded),
        "test_date_count": form["test_date_count"],
    }, None


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    runs = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).all()
    if status in RUN_STATUSES:
        runs = [r for r in runs if r.status == status]
    if scope == "mine":
        runs = [r for r in runs if r.instructor_id == current_user.id]

    # Semester descending (unset last), then study program asc, then level asc.
    runs.sort(key=lambda r: ((r.study_program or "￿"), (r.course_level or "￿")))
    runs.sort(key=lambda r: r.semester or "", reverse=True)

    # Staff-role users are excluded from progression figures, including the
    # Enrolled count.
    enrolled_counts = {
        r.id: sum(1 for e in r.enrollments if not e.user.is_staff) for r in runs
    }

    base.update(
        {
            "course_runs": runs,
            "enrolled_counts": enrolled_counts,
            "status_filter": status if status in RUN_STATUSES else "all",
            "scope_filter": "mine" if scope == "mine" else "all",
            "status_labels": RUN_STATUS_LABELS,
            "status_badges": RUN_STATUS_BADGES,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(
    slug: str,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    form = {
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
    _run_form_base(
        base, db, ctx.course, "Create course run",
        f"/courses/{slug}/instructor/courseruns/new/", form,
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_course_run_post(
    slug: str,
    request: Request,
    response: Response,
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
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    form = {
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
    cleaned, error = _clean_run_form(db, form)
    if error:
        base = _instructor_base_ctx(request, response, ctx, current_user, db)
        base["messages"] = [{"type": "error", "message": error}]
        _run_form_base(
            base, db, ctx.course, "Create course run",
            f"/courses/{slug}/instructor/courseruns/new/", form,
        )
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    run = CourseRun(course_id=ctx.course.id, **cleaned)
    db.add(run)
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

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    form = {
        "title": course_run.title,
        "semester": course_run.semester or "",
        "study_program": course_run.study_program or "",
        "course_level": course_run.course_level or "",
        "instructor": str(course_run.instructor_id) if course_run.instructor_id else "",
        "status": course_run.status,
        "start_date": course_run.start_date.isoformat(),
        "end_date": course_run.end_date.isoformat(),
        "weeks": course_run.weeks,
        "excluded_weeks": ", ".join(str(w) for w in excluded),
        "test_date_count": course_run.test_date_count,
    }
    _run_form_base(
        base, db, ctx.course, "Edit course run",
        f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", form,
        assigned=course_run.instructor,
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_course_run_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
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
    ctx: CourseContext = Depends(require_run_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    form = {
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
    cleaned, error = _clean_run_form(db, form)
    if error:
        base = _instructor_base_ctx(request, response, ctx, current_user, db)
        base["messages"] = [{"type": "error", "message": error}]
        _run_form_base(
            base, db, ctx.course, "Edit course run",
            f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", form,
            assigned=course_run.instructor,
        )
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    for field, value in cleaned.items():
        setattr(course_run, field, value)
    db.commit()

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

    base.update(
        {
            "course_run": course_run,
            "excluded_weeks": excluded,
            "status_labels": RUN_STATUS_LABELS,
            "status_badges": RUN_STATUS_BADGES,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_schedule.html", base)


# ---- Course run overview ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/")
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
                "Pace",
                "Completed Units",
                "Total Units",
                "Passed Tests",
                "Total Tests",
                "Failed",
                "Next Unit",
                "Next Test",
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
                    p.failed_tests,
                    p.next_unit or "",
                    p.next_test or "",
                    p.status.label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename={slug}-run-{course_run_id}-overview.csv"
            },
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "next_test_summary": calc.get_next_test_summary(participants),
            "status_labels": RUN_STATUS_LABELS,
            "status_badges": RUN_STATUS_BADGES,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Student detail ----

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
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.user_id == user_id,
            CourseUser.course_id == ctx.course.id,
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404)
    student = course_user.user

    calc = ProgressCalculator(db, ctx.course)
    info = calc.get_participant_detail(student)

    enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == student.id,
            CourseRun.course_id == ctx.course.id,
        )
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )

    unit_progress = (
        db.query(UnitProgress)
        .join(UnitProgress.unit)
        .filter(
            UnitProgress.user_id == student.id,
            Unit.course_id == ctx.course.id,
        )
        .order_by(Unit.running_number)
        .all()
    )
    finished_units = [up for up in unit_progress if up.finished_at]
    in_progress_units = [
        up for up in unit_progress if up.started_at and not up.finished_at
    ]

    sittings = (
        db.query(TestRegistration)
        .join(TestRegistration.test)
        .filter(
            TestRegistration.user_id == student.id,
            Test.course_id == ctx.course.id,
        )
        .all()
    )
    sittings.sort(key=lambda r: (r.test_date.scheduled_at, r.test.running_number))

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "student": student,
            "info": info,
            "enrollments": enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "sittings": sittings,
            "status_labels": RUN_STATUS_LABELS,
            "status_badges": RUN_STATUS_BADGES,
        }
    )
    return _templates().TemplateResponse(request, "courses/student_detail.html", base)


# ---- Course run enrollments ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_viewer),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .order_by(CourseRunEnrollment.enrolled_at)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    candidates = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    candidates = [cu for cu in candidates if cu.user_id not in enrolled_user_ids]
    candidates.sort(key=lambda cu: cu.user.username.lower())

    # Per enrollment: the course's other runs this participant is not already
    # enrolled in, as destinations for "Move to another run".
    all_runs = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).all()
    move_candidates: dict[int, list[CourseRun]] = {}
    for e in enrollments:
        held_run_ids = {
            enr.course_run_id
            for enr in db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == e.user_id,
                CourseRun.course_id == ctx.course.id,
            )
            .all()
        }
        move_candidates[e.id] = [r for r in all_runs if r.id not in held_run_ids]

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    can_manage = ctx.is_instructor or current_user.is_staff
    if not can_manage and not any(
        m.get("message") == ONLY_INSTRUCTORS_MESSAGE for m in base["messages"]
    ):
        base["messages"] = [
            *base["messages"],
            {"type": "warning", "message": ONLY_INSTRUCTORS_MESSAGE},
        ]
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "candidates": candidates,
            "move_candidates": move_candidates,
            "can_manage": can_manage,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/enroll/")
async def course_run_enroll(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_enrollment_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if existing:
        add_flash(
            redirect, request,
            f"{course_user.user.username} is already enrolled in {course_run.title}.", "warning",
        )
        return redirect

    sequence = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRun.course_id == ctx.course.id,
        )
        .count()
    ) + 1

    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=sequence,
    )
    db.add(enrollment)
    db.commit()

    add_flash(
        redirect, request,
        f"Enrolled {course_user.user.username} in {course_run.title}.", "success",
    )
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove/")
async def course_run_unenroll(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_enrollment_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    username = enrollment.user.username
    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move/")
async def course_run_move_enrollment(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_enrollment_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )

    already = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == enrollment.user_id,
            CourseRunEnrollment.course_run_id == target_run_id,
        )
        .first()
    )
    if already:
        add_flash(
            redirect, request,
            f"{enrollment.user.username} is already enrolled in {target_run.title}.", "warning",
        )
        return redirect

    username = enrollment.user.username
    enrollment.course_run_id = target_run_id
    db.commit()

    add_flash(redirect, request, f"Moved {username} to {target_run.title}.", "success")
    return redirect


# ---- Test dates (per run): list + generation ----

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
            "status_labels": RUN_STATUS_LABELS,
            "status_badges": RUN_STATUS_BADGES,
        }
    )
    return _templates().TemplateResponse(request, "courses/create_test_dates.html", base)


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
    writer.writerow(["Name", "Email", "Test", "Registered At", "Score (%)"])
    for reg in registrations:
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                reg.result.score if reg.result and reg.result.score is not None else "",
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

def _next_not_yet_passed_test(db: Session, course: Course, user_id: int) -> Test | None:
    """The lowest-numbered test of the course for which the user has no
    attended-and-passed result. None if every test has been passed."""
    regs = (
        db.query(TestRegistration)
        .join(TestRegistration.test)
        .filter(TestRegistration.user_id == user_id, Test.course_id == course.id)
        .all()
    )
    passed_ids = {
        r.test_id for r in regs if r.result and r.result.attended and r.result.passed
    }
    for test in course.tests:
        if test.id not in passed_ids:
            return test
    return None


def _resolve_correction_test(
    db: Session, course: Course, user: User, test_id: str
) -> tuple[Test | None, str | None]:
    """Resolve the test chosen in a correction form; an empty choice means the
    participant's next not-yet-passed test. Returns (test, error message)."""
    if test_id.strip():
        if not test_id.strip().isdigit():
            raise HTTPException(status_code=404)
        test = db.get(Test, int(test_id.strip()))
        if not test or test.course_id != course.id:
            raise HTTPException(status_code=404)
        return test, None
    test = _next_not_yet_passed_test(db, course, user.id)
    if test is None:
        return None, (
            f"{user.username} has passed every test of this course — "
            "please choose a test explicitly."
        )
    return test, None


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

    course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    participants = sorted((cu.user for cu in course_users), key=lambda u: u.username.lower())

    next_tests = {
        reg.user_id: _next_not_yet_passed_test(db, ctx.course, reg.user_id)
        for reg in registrations
    }

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "participants": participants,
            "tests": ctx.course.tests,
            "next_tests": next_tests,
        }
    )
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add-participant/")
async def test_results_add_participant(
    slug: str,
    test_date_id: int,
    request: Request,
    user_id: int = Form(...),
    test_id: str = Form(default=""),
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

    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.user_id == user_id,
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404)
    user = course_user.user

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )

    test, error = _resolve_correction_test(db, ctx.course, user, test_id)
    if test is None:
        add_flash(redirect, request, error or "Please choose a test.", "error")
        return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user.id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        add_flash(
            redirect, request,
            f"{user.username} is already registered for {test.title} on this test date.",
            "warning",
        )
        return redirect

    db.add(TestRegistration(user_id=user.id, test_id=test.id, test_date_id=test_date_id))
    db.commit()

    add_flash(redirect, request, f"Registered {user.username} for {test.title}.", "success")
    return redirect


@router.post(
    "/{slug}/instructor/test-dates/{test_date_id}/results/registrations/{registration_id}/change-test/"
)
async def test_results_change_test(
    slug: str,
    test_date_id: int,
    registration_id: int,
    request: Request,
    test_id: str = Form(default=""),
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

    reg = db.get(TestRegistration, registration_id)
    if not reg or reg.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )

    test, error = _resolve_correction_test(db, ctx.course, reg.user, test_id)
    if test is None:
        add_flash(redirect, request, error or "Please choose a test.", "error")
        return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == reg.user_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        add_flash(
            redirect, request,
            f"{reg.user.username} is already registered for {test.title} on this test date.",
            "warning",
        )
        return redirect

    reg.test_id = test.id
    db.commit()

    add_flash(
        redirect, request,
        f"Moved {reg.user.username}'s registration to {test.title}.",
        "success",
    )
    return redirect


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
        score_key = f"score_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        score_str = str(form.get(score_key, "")).strip()
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        score: float | None = None
        score_invalid = False
        if score_str:
            try:
                score = float(score_str)
            except ValueError:
                score_invalid = True
            else:
                if not 0 <= score <= 100:
                    score_invalid = True

        if score_invalid:
            errors.append(
                f"Score for {reg.user.full_name} must be a percentage between 0 and 100; "
                f"\"{score_str}\" was not saved."
            )
            # Keep whatever score is already stored for this registration.
            score = reg.result.score if reg.result else None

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
    if errors:
        add_flash(redirect, request, " ".join(errors), "error")
    else:
        add_flash(redirect, request, "Test results saved.", "success")
    return redirect
