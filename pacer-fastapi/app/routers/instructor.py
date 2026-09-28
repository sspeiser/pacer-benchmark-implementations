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
from sqlalchemy.orm import joinedload, Session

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


def _instructor_base_ctx(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
) -> dict:
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)

    # Active runs where current user is the assigned instructor
    active_assigned_runs = (
        db.query(CourseRun)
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
        "instructor_active_runs": active_assigned_runs,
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
STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
RUN_STATUSES = ["active", "completed", "demo"]
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


def _instructor_candidates(db: Session, ctx: CourseContext) -> list[User]:
    """Every staff user together with every instructor of the course."""
    staff = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    instructors = (
        db.query(User)
        .join(CourseUser, CourseUser.user_id == User.id)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_instructor == True,  # noqa: E712
        )
        .all()
    )
    by_id: dict[int, User] = {}
    for u in list(staff) + list(instructors):
        by_id[u.id] = u
    return sorted(by_id.values(), key=lambda u: u.username or u.email)


def _sort_course_runs(runs: list[CourseRun]) -> list[CourseRun]:
    """Semester descending (unset last), then study program and course level ascending."""
    runs = sorted(runs, key=lambda r: ((r.study_program or ""), (r.course_level or "")))
    with_semester = [r for r in runs if r.semester]
    without_semester = [r for r in runs if not r.semester]
    with_semester.sort(key=lambda r: r.semester or "", reverse=True)
    return with_semester + without_semester


def _parse_excluded_weeks(raw: str) -> str:
    weeks: list[int] = []
    for part in raw.replace(",", " ").split():
        try:
            weeks.append(int(part))
        except ValueError:
            continue
    return json.dumps(weeks)


def _run_form_ctx(base: dict, db: Session, ctx: CourseContext, course_run: CourseRun | None) -> dict:
    candidates = _instructor_candidates(db, ctx)
    candidate_ids = {u.id for u in candidates}
    if course_run and course_run.instructor and course_run.instructor.id not in candidate_ids:
        candidates.append(course_run.instructor)
    base.update(
        {
            "course_run": course_run,
            "instructor_candidates": candidates,
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "run_statuses": RUN_STATUSES,
        }
    )
    return base


@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)
    if status in RUN_STATUSES:
        query = query.filter(CourseRun.status == status)
    # Only instructors/staff can filter by their runs
    if scope == "my" and ctx.is_staff_or_course_instructor:
        query = query.filter(CourseRun.instructor_id == current_user.id)

    course_runs = _sort_course_runs(query.all())

    # Compute non-staff enrollment count per run (Requirement 6)
    enrolled_count_map: dict[int, int] = {}
    for run in course_runs:
        count = (
            db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(
                CourseRunEnrollment.course_run_id == run.id,
                User.is_staff == False,  # noqa: E712
            )
            .count()
        )
        enrolled_count_map[run.id] = count

    base.update(
        {
            "course_runs": course_runs,
            "status_filter": status if status in RUN_STATUSES else "all",
            "scope_filter": "my" if scope == "my" else "all",
            "enrolled_count_map": enrolled_count_map,
            "can_edit": ctx.is_staff_or_course_instructor,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_new_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base = _run_form_ctx(base, db, ctx, None)
    base["mode"] = "create"
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_new_post(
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
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    status = status if status in RUN_STATUSES else "active"

    if status != "demo" and semester.strip() and not SEMESTER_RE.match(semester.strip()):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302
        )
        add_flash(redirect, request, SEMESTER_ERROR, "error")
        return redirect

    course_run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=semester.strip() or None,
        study_program=study_program if study_program in STUDY_PROGRAMS else None,
        course_level=course_level if course_level in COURSE_LEVELS else None,
        instructor_id=int(instructor) if instructor.strip() else None,
        status=status,
        start_date=date.fromisoformat(start_date),
        end_date=date.fromisoformat(end_date),
        weeks=weeks,
        excluded_weeks=_parse_excluded_weeks(excluded_weeks),
        test_date_count=test_date_count,
    )
    db.add(course_run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []
    base = _run_form_ctx(base, db, ctx, course_run)
    base["mode"] = "edit"
    base["excluded_weeks_str"] = ", ".join(str(w) for w in excluded)
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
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
    excluded_weeks: str = Form(default=""),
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

    status = status if status in RUN_STATUSES else "active"

    if status != "demo" and semester.strip() and not SEMESTER_RE.match(semester.strip()):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, SEMESTER_ERROR, "error")
        return redirect

    course_run.title = title.strip()
    course_run.semester = semester.strip() or None
    course_run.study_program = study_program if study_program in STUDY_PROGRAMS else None
    course_run.course_level = course_level if course_level in COURSE_LEVELS else None
    course_run.instructor_id = int(instructor) if instructor.strip() else None
    course_run.status = status
    course_run.start_date = date.fromisoformat(start_date)
    course_run.end_date = date.fromisoformat(end_date)
    course_run.weeks = weeks
    course_run.excluded_weeks = _parse_excluded_weeks(excluded_weeks)
    course_run.test_date_count = test_date_count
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
    ctx: CourseContext = Depends(get_course_context),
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


# ---- Course run overview ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
def course_run_overview(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    format: str = "html",
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # CSV export requires instructor access
    can_edit = ctx.is_staff_or_course_instructor

    if format == "csv" and can_edit:
        calc = ProgressCalculator(db, ctx.course)
        participants = calc.get_run_participant_overview(course_run_id)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["Name", "Email", "Completed Units", "Total Units",
             "Passed Tests", "Total Tests", "Failed", "Next Unit",
             "Next Test", "Status"]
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
                    p.failed_tests,
                    p.next_unit or "",
                    p.next_test or "",
                    p.status_label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={course_run.title}-overview.csv"},
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_run_participant_overview(course_run_id)
    base.update({
        "course_run": course_run,
        "participants": participants,
        "can_edit": can_edit,
    })
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Course run enrollments ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Allow viewing for any course participant; restrict mutating to instructors/staff
    can_edit = ctx.is_staff_or_course_instructor

    # Enrolled participants in this run
    enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.user)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    # Course participants not yet enrolled in this run (for the enroll select)
    all_participants = (
        db.query(CourseUser)
        .join(CourseUser.user)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    available_participants = [
        cu for cu in all_participants if cu.user_id not in enrolled_user_ids
    ]

    # Build candidate runs per enrollment (for "Move to another run")
    # Requirement 4: Only offer runs the participant is NOT already enrolled in,
    # and NEVER offer the run they're being moved from.
    all_course_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .all()
    )
    move_candidates: dict[int, list[CourseRun]] = {}  # enrollment_id -> candidate runs
    for enrollment in enrollments:
        # Get all runs this user is already enrolled in
        user_enrolled_run_ids = {
            e.course_run_id
            for e in db.query(CourseRunEnrollment).filter(
                CourseRunEnrollment.user_id == enrollment.user_id
            )
        }
        # Candidate runs: not current run, not already enrolled
        candidates = [
            r for r in all_course_runs
            if r.id != course_run_id and r.id not in user_enrolled_run_ids
        ]
        move_candidates[enrollment.id] = candidates

    base.update({
        "course_run": course_run,
        "enrollments": enrollments,
        "available_participants": available_participants if can_edit else [],
        "move_candidates": move_candidates if can_edit else {},
        "can_edit": can_edit,
    })
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    course_user_id: int = Form(None),
    remove_course_run_enrollment_id: int = Form(None),
    target_run_id: int = Form(None),
    course_run_enrollment_id: int = Form(None),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Only instructors (or staff) can change enrollments
    if not ctx.is_staff_or_course_instructor:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=302,
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Determine which action was taken by checking form data
    form_data = request.form()
    raw_form = dict(form_data) if callable(form_data) else {}

    # Handle move action (per-row "Move to another run")
    # Requirement 3 & 4: Move participant from one run to another
    if target_run_id and course_run_enrollment_id:
        enrollment = db.get(CourseRunEnrollment, int(course_run_enrollment_id))
        if not enrollment or enrollment.course_run_id != course_run_id:
            raise HTTPException(status_code=404)
        target_run = db.get(CourseRun, int(target_run_id))
        if not target_run or target_run.course_id != ctx.course.id:
            raise HTTPException(status_code=404)
        username = enrollment.user.username

        # Remove from current run
        db.delete(enrollment)
        # Add to target run (update sequence)
        new_sequence = len(target_run.enrollments) + 1
        new_enrollment = CourseRunEnrollment(
            user_id=enrollment.user_id,
            course_run_id=target_run_id,
            sequence=new_sequence,
        )
        db.add(new_enrollment)
        db.commit()
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=302,
        )
        add_flash(redirect, request, f"Moved {username} to {target_run.title}.", "success")
        return redirect

    # Handle remove action (per-row button in its own form)
    if remove_course_run_enrollment_id:
        enrollment = db.get(CourseRunEnrollment, int(remove_course_run_enrollment_id))
        if not enrollment or enrollment.course_run_id != course_run_id:
            raise HTTPException(status_code=404)
        username = enrollment.user.username
        db.delete(enrollment)
        db.commit()
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=302,
        )
        add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
        return redirect

    # Handle enroll action (select + submit)
    if course_user_id:
        course_user = db.get(CourseUser, int(course_user_id))
        if not course_user or course_user.course_id != ctx.course.id:
            raise HTTPException(status_code=404)
        username = course_user.user.username

        # Check not already enrolled
        existing = (
            db.query(CourseRunEnrollment)
            .filter(
                CourseRunEnrollment.user_id == course_user.user_id,
                CourseRunEnrollment.course_run_id == course_run_id,
            )
            .first()
        )
        if not existing:
            enrollment = CourseRunEnrollment(
                user_id=course_user.user_id,
                course_run_id=course_run_id,
                sequence=len(course_run.enrollments) + 1,
            )
            db.add(enrollment)
            db.commit()
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
                status_code=302,
            )
            add_flash(redirect, request, f"Enrolled {username} in {course_run.title}.", "success")
            return redirect

    # Fallback: redirect to enrollments page
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=302,
    )
    return redirect


# ---- Test date generation ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def create_test_dates_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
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

    base.update({
        "course_run": course_run, 
        "existing_dates": existing_dates, 
        "tests": tests,
        "can_edit": ctx.is_staff_or_course_instructor,
    })
    return _templates().TemplateResponse(request, "courses/create_test_dates.html", base)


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


# ---- Test results ----


def _next_not_yet_passed_test(
    user_id: int,
    course: Course,
    db: Session,
) -> Test | None:
    """Find the lowest-numbered test in the course for which the user has no passing result.

    A passing result requires attended=True AND passed=True.
    A test that was failed, missed, ungraded, or merely registered-for does NOT count as passed.
    """
    for test in course.tests:  # tests are already ordered by running_number
        # Check if user has a passing result for this test (any registration)
        passing = (
            db.query(TestRegistration)
            .join(TestResult)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .first()
        )
        if not passing:
            return test
    return None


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
        .options(
            # Eager-load to avoid N+1 when checking user in template
            joinedload(TestRegistration.user),
            joinedload(TestRegistration.test),
            joinedload(TestRegistration.result),
        )
        .order_by(TestRegistration.registered_at)
        .all()
    )

    # Get all course participants (for "add walk-in" select)
    course_users = (
        db.query(CourseUser)
        .join(CourseUser.user)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )

    # IDs of users already registered for this test date
    registered_user_ids = {r.user_id for r in registrations}
    available_participants = [
        cu for cu in course_users if cu.user_id not in registered_user_ids
    ]

    # Pre-compute next-not-yet-passed test for each available participant
    # (used to set the default in the add-participant form)
    next_test_map: dict[int, int] = {}  # user_id -> default test_id
    for cu in available_participants:
        nxt = _next_not_yet_passed_test(cu.user_id, ctx.course, db)
        if nxt:
            next_test_map[cu.user_id] = nxt.id

    # Pre-compute next-not-yet-passed test for each registered participant
    # (used to pre-select the change-test dropdown default)
    reg_next_test_map: dict[int, int] = {}  # registration_id -> default test_id
    for reg in registrations:
        nxt = _next_not_yet_passed_test(reg.user_id, ctx.course, db)
        if nxt:
            reg_next_test_map[reg.id] = nxt.id

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "test_date": test_date,
        "registrations": registrations,
        "course_tests": ctx.course.tests,  # all tests ordered by running_number
        "available_participants": available_participants,
        "participant_default_test": next_test_map,
        "registration_next_test": reg_next_test_map,
    })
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

    # Validate every percentage before storing anything, so an invalid entry
    # leaves the existing results untouched.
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


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add")
def test_results_add_walkin(
    slug: str,
    test_date_id: int,
    request: Request,
    response: Response,
    participant_user_id: int = Form(...),
    test_choice_id: int = Form(None),  # None means use default (next not-yet-passed)
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Register a walk-in participant for the test date.

    Adds a registration without any score, pass/fail, attendance or notes.
    No deadline or timing restriction (Requirement 8).
    Duplicate registration is refused (Requirement 9).
    """
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    participant_user = db.get(User, participant_user_id)
    if not participant_user:
        raise HTTPException(status_code=404)

    # Verify participant is in this course
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.user_id == participant_user_id,
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not course_user:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
            status_code=302,
        )
        add_flash(redirect, request, "User is not a participant of this course.", "error")
        return redirect

    # Determine the test to register for
    if test_choice_id:
        target_test = db.get(Test, test_choice_id)
        if not target_test or target_test.course_id != ctx.course.id:
            raise HTTPException(status_code=404)
    else:
        # Use next not-yet-passed test as default
        target_test = _next_not_yet_passed_test(participant_user_id, ctx.course, db) if participant_user_id else None
        if target_test is None:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
                status_code=302,
            )
            add_flash(
                redirect,
                request,
                f"{participant_user.username} has passed all tests — please choose a test explicitly.",
                "error",
            )
            return redirect

    # Check for duplicate registration (Requirement 9)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == participant_user_id,
            TestRegistration.test_id == target_test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
            status_code=302,
        )
        add_flash(
            redirect,
            request,
            f"{participant_user.username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    # Create the registration (no result — no score, no pass/fail, attendance unmarked)
    new_reg = TestRegistration(
        user_id=participant_user_id,
        test_id=target_test.id,
        test_date_id=test_date_id,
    )
    db.add(new_reg)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
        status_code=302,
    )
    add_flash(
        redirect,
        request,
        f"{participant_user.username} registered for {target_test.title}.",
        "success",
    )
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/change-test")
def test_results_change_test(
    slug: str,
    test_date_id: int,
    request: Request,
    response: Response,
    registration_id: int = Form(...),
    new_test_id: int = Form(None),  # None means use default (next not-yet-passed)
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change which test a registration is for.

    The registration stays on the same test date; only the test changes.
    Existing score, pass/fail, attendance and notes are preserved (Requirement 6).
    No deadline or timing restriction (Requirement 8).
    Duplicate registration is refused (Requirement 9).
    """
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    registration = db.get(TestRegistration, registration_id)
    if not registration or registration.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    # Determine the target test
    if new_test_id:
        target_test = db.get(Test, new_test_id)
        if not target_test or target_test.course_id != ctx.course.id:
            raise HTTPException(status_code=404)
    else:
        # Use next not-yet-passed test as default
        target_test = _next_not_yet_passed_test(registration.user_id, ctx.course, db)
        if target_test is None:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
                status_code=302,
            )
            add_flash(
                redirect,
                request,
                f"{registration.user.username} has passed all tests — please choose a test explicitly.",
                "error",
            )
            return redirect

    # Check for duplicate registration (Requirement 9)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == registration.user_id,
            TestRegistration.test_id == target_test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing and existing.id != registration.id:
        username = registration.user.username
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
            status_code=302,
        )
        add_flash(
            redirect,
            request,
            f"{username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    # If same test, nothing to do (but don't error)
    if registration.test_id == target_test.id:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
            status_code=302,
        )
        add_flash(redirect, request, "No change — already registered for this test.", "info")
        return redirect

    # Change the test (Requirement 6: all other fields preserved)
    registration.test_id = target_test.id
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
        status_code=302,
    )
    add_flash(
        redirect,
        request,
        f"{registration.user.username} moved to {target_test.title}.",
        "success",
    )
    return redirect
