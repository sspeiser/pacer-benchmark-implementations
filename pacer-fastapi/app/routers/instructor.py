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
from sqlalchemy import func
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

    # Active runs where this user is the assigned instructor (for sidebar).
    active_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.status == "active",
            CourseRun.instructor_id == current_user.id,
        )
        .all()
    )

    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "messages": messages,
        "csrf_token": csrf_token,
        "active_runs_instructor": active_runs,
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

    # Stats — exclude staff users and people enrolled only in Demo runs.
    all_non_demo_ids = (
        db.query(CourseRun.id)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.is_demo == False,  # noqa: E712
        )
        .all()
    )
    non_demo_ids_set = {r[0] for r in all_non_demo_ids}

    if non_demo_ids_set:
        enrolled_user_ids = (
            db.query(CourseRunEnrollment.user_id)
            .filter(
                CourseRunEnrollment.course_run_id.in_(list(non_demo_ids_set)),
            )
            .distinct()
            .all()
        )
        if enrolled_user_ids:
            user_ids = {r[0] for r in enrolled_user_ids}
            staff_ids = {
                s.id
                for s in db.query(User)
                .filter(User.id.in_(user_ids), User.is_staff == True)  # noqa: E712
                .all()
            }
            participant_count = (
                db.query(CourseUser)
                .filter(
                    CourseUser.course_id == ctx.course.id,
                    CourseUser.is_participant == True,  # noqa: E712
                    CourseUser.user_id.in_(list(user_ids)),
                    User.is_staff == False,  # noqa: E712
                )
                .count()
            )
        else:
            participant_count = 0
    else:
        participant_count = 0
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

# ---- Course runs list ----

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


def _get_instructor_candidates(db: Session, ctx: CourseContext) -> list[User]:
    """Return every staff user union course instructors."""
    # Staff users (active only)
    staff = (
        db.query(User)
        .filter(User.is_staff == True, User.is_active == True)  # noqa: E712
        .all()
    )
    # Course instructors
    course_instructors = (
        db.query(User)
        .join(CourseUser, User.id == CourseUser.user_id)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_instructor == True,  # noqa: E712
        )
        .distinct()
        .all()
    )
    # Union (deduplicate by id)
    seen = set()
    result: list[User] = []
    for u in staff + course_instructors:
        if u.id not in seen:
            seen.add(u.id)
            result.append(u)
    return result


def _build_courserun_list_ctx(
    db: Session, ctx: CourseContext, status_filter: str = "all", scope_filter: str = "all", current_user: User | None = None
) -> dict:
    """Query and sort course runs according to the spec."""

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    if status_filter != "all":
        query = query.filter(CourseRun.status == status_filter)

    # Scope filter — "My runs" narrows by assigned instructor
    if scope_filter == "my" and current_user:
        query = query.filter(CourseRun.instructor_id == current_user.id)

    runs = query.all()

    # Sort: semester DESC (newer first), study_program ASC, course_level ASC; unset semester last
    def sort_key(run):
        sem = run.semester or ""
        sp = run.study_program or ""
        cl = run.course_level or ""
        has_sem = 0 if sem else 1  # 1 pushes to bottom (sorts after 0)

        if len(sem) >= 4 and sem[:4].isdigit():
            year = int(sem[:4])
            season = sem[5:] if len(sem) > 5 else ""
            # SS=1, WS=2 so -2 < -1 means WS sorts before SS in DESC order
            s_key = -2 if season == "WS" else (-1 if season == "SS" else 0)
            return (has_sem, -year, s_key, sp, cl)
        else:
            # For invalid/unknown semesters, sort by the full string reversed (DESC)
            negated = tuple(-ord(c) for c in sem)
            return (has_sem, 0, 0, sp, cl) + negated

    runs.sort(key=sort_key)

    # Enrolled counts per run (exclude staff users and demo-run enrollments).
    non_demo_ids = [r.id for r in runs if not r.is_demo]
    enrolled_counts: dict[int, int] = {}
    if non_demo_ids:
        # Gather all non-demo user ids across the filtered runs.
        non_demo_users = (
            db.query(CourseRunEnrollment.user_id)
            .filter(CourseRunEnrollment.course_run_id.in_(non_demo_ids))
            .distinct()
            .all()
        )
        if non_demo_users:
            user_ids = {u[0] for u in non_demo_users}
            staff_ids = {
                s.id
                for s in db.query(User)
                .filter(User.id.in_(user_ids), User.is_staff == True)  # noqa: E712
                .all()
            }
            # Count enrollments excluding demo runs and staff users.
            rows = (
                db.query(CourseRunEnrollment.course_run_id, func.count(CourseRunEnrollment.id))
                .filter(
                    CourseRunEnrollment.course_run_id.in_(non_demo_ids),
                    CourseRunEnrollment.user_id.notin_(staff_ids) if staff_ids else True,  # type: ignore[union-attr]
                )
                .group_by(CourseRunEnrollment.course_run_id)
                .all()
            )
            enrolled_counts = {row[0]: row[1] for row in rows}

    return {
        "course_runs": runs,
        "enrolled_counts": enrolled_counts,
        "status_filter": status_filter,
        "scope_filter": scope_filter,
    }


@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    status_filter = request.query_params.get("status", "all")
    scope_filter = request.query_params.get("scope", "all")

    if status_filter not in ("all", "active", "completed", "demo"):
        status_filter = "all"
    if scope_filter not in ("all", "my"):
        scope_filter = "all"

    list_ctx = _build_courserun_list_ctx(db, ctx, status_filter, scope_filter, current_user)
    instructors = _get_instructor_candidates(db, ctx)

    base.update({**list_ctx, "instructors": instructors})
    return _templates().TemplateResponse(request, "courses/course_runs_list.html", base)


# ---- Create course run ----

@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_courserun_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructors = _get_instructor_candidates(db, ctx)
    base.update({"instructors": instructors})
    return _templates().TemplateResponse(request, "courses/create_courserun.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_courserun_post(
    slug: str,
    request: Request,
    response: Response,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    messages = get_and_clear_flash(request, response)

    # Parse start/end dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except ValueError:
        pass  # let form handle it
    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        pass

    # Validate semester format (except for Demo runs)
    if status != "demo" and semester and not SEMESTER_PATTERN.fullmatch(semester):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/new/", status_code=303)
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    # Parse instructor
    instructor_id: int | None = None
    if instructor.strip():
        try:
            instructor_id = int(instructor)
            if db.get(User, instructor_id) is None:
                instructor_id = None
        except ValueError:
            instructor_id = None

    # Build excluded_weeks as JSON array
    parsed_excluded: list[int] = []
    if excluded_weeks.strip():
        for part in excluded_weeks.split(","):
            part = part.strip()
            if part:
                try:
                    parsed_excluded.append(int(part))
                except ValueError:
                    pass

    run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=semester or None,
        study_program=study_program or None,
        course_level=course_level or None,
        instructor_id=instructor_id,
        status=status,
        is_demo=(status == "demo"),
        start_date=sd,
        end_date=ed,
        weeks=max(weeks, 1),
        excluded_weeks=json.dumps(parsed_excluded),
        test_date_count=max(test_date_count, 0),
    )
    db.add(run)
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "COURSERUN_CREATE", "course_run", run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Edit course run ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_courserun_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    instructors = _get_instructor_candidates(db, ctx)

    try:
        excluded = json.loads(run.excluded_weeks)
        if not isinstance(excluded, list):
            excluded = []
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({
        "run": run,
        "instructors": instructors,
        "excluded_weeks": excluded,
    })
    return _templates().TemplateResponse(request, "courses/edit_courserun.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_courserun_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    title: str = Form(...),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    weeks: int = Form(12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Parse start/end dates
    try:
        sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    except ValueError:
        sd = run.start_date

    try:
        ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        ed = run.end_date

    # Validate semester format (except for Demo runs)
    if status != "demo" and semester and not SEMESTER_PATTERN.fullmatch(semester):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=303)
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    # Parse instructor
    instructor_id: int | None = None
    if instructor.strip():
        try:
            instructor_id = int(instructor)
            if db.get(User, instructor_id) is None:
                instructor_id = None
        except ValueError:
            instructor_id = None

    # Build excluded_weeks as JSON array
    parsed_excluded: list[int] = []
    if excluded_weeks.strip():
        for part in excluded_weeks.split(","):
            part = part.strip()
            if part:
                try:
                    parsed_excluded.append(int(part))
                except ValueError:
                    pass

    run.title = title
    run.semester = semester or None
    run.study_program = study_program or None
    run.course_level = course_level or None
    run.instructor_id = instructor_id
    run.status = status
    run.is_demo = (status == "demo")
    run.start_date = sd
    run.end_date = ed
    run.weeks = max(weeks, 1)
    run.excluded_weeks = json.dumps(parsed_excluded)
    run.test_date_count = max(test_date_count, 0)

    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "COURSERUN_UPDATE", "course_run", run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def courserun_test_dates_page(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Course run test dates page (under the run's own address)."""
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    test_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    base.update({
        "course_run": run,
        "test_dates": test_dates,
        "tests": ctx.course.tests,
    })
    return _templates().TemplateResponse(request, "courses/course_run_testdates.html", base)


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


# ---- Course-run overview ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview", response_class=HTMLResponse)
def run_overview(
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

    calc = ProgressCalculator(db, ctx.course)
    run_participants = calc.get_run_participants(course_run_id)

    base.update({
        "course_run": course_run,
        "run_participants": run_participants,
        "format": request.query_params.get("format", "html"),
    })
    return _templates().TemplateResponse(request, "courses/run_overview.html", base)


# ---- Course-run enrollments management ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def run_enrollments_manage(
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

    enrolled_users = []
    for enr in course_run.enrollments:
        enrolled_users.append(enr.user)

    # Course participants not yet enrolled in this run
    available = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    enrolled_user_ids = {e.user_id for e in course_run.enrollments}
    available_participants = [cu for cu in available if cu.user_id not in enrolled_user_ids]

    # All non-demo runs on this course (for the Move-to-another-run select).
    all_course_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.is_demo == False,  # noqa: E712
        )
        .order_by(CourseRun.id)
        .all()
    )

    # Non-demo run ids across the course.
    non_demo_run_ids = {r.id for r in all_course_runs}

    # All enrollments across the course for each enrolled user's "runs enrolled".
    enrollment_rows = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.course_run_id.in_([cr.id for cr in all_course_runs]),
        )
        .all()
    )
    user_enrolled_run_ids: dict[int, set[int]] = {}
    for e in enrollment_rows:
        user_enrolled_run_ids.setdefault(e.user_id, set()).add(e.course_run_id)

    # Per-enrolled-user: count of runs enrolled (non-demo only).
    from collections import defaultdict
    user_enroll_counts: dict[int, int] = defaultdict(int)
    for e in enrollment_rows:
        user_enroll_counts[e.user_id] += 1

    base.update({
        "course_run": course_run,
        "enrolled_users": enrolled_users,
        "available_participants": available_participants,
        "all_course_runs": all_course_runs,
        "non_demo_run_ids": non_demo_run_ids,
        "user_enrolled_run_ids": user_enrolled_run_ids,
        "user_enroll_counts": dict(user_enroll_counts),
    })
    return _templates().TemplateResponse(request, "courses/run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def run_enrollments_action(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    course_user_id: int = Form(default=0),
    remove_user_id: int = Form(default=0),
    target_run_id: int = Form(default=0),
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

    # ---- Move participant to another run ----
    if target_run_id > 0:
        # Find the existing enrollment in the source run for this user.
        move_enr = (
            db.query(CourseRunEnrollment)
            .filter(
                CourseRunEnrollment.user_id == course_user_id,
                CourseRunEnrollment.course_run_id == course_run_id,
            )
            .first()
        )
        if not move_enr:
            return RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
                status_code=303,
            )
        target_run = db.get(CourseRun, target_run_id)
        if not target_run or target_run.course_id != ctx.course.id or target_run.is_demo:
            return RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
                status_code=303,
            )
        title = target_run.title
        participant = move_enr.user
        # Delete the source enrollment and create a new one.
        db.delete(move_enr)
        new_enr = CourseRunEnrollment(
            user_id=move_enr.user_id,
            course_run_id=target_run_id,
        )
        db.add(new_enr)
        db.commit()

        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, f"Moved {participant.username} to {title}.", "success")
        return redirect

    # Remove action
    if remove_user_id > 0:
        enr = (
            db.query(CourseRunEnrollment)
            .filter(
                CourseRunEnrollment.course_run_id == course_run_id,
                CourseRunEnrollment.user_id == remove_user_id,
            )
            .first()
        )
        if enr:
            participant = enr.user
            title = course_run.title
            db.delete(enr)
            db.commit()

            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
                status_code=303,
            )
            add_flash(redirect, request, f"Removed {participant.username} from {title}.", "success")
            return redirect

    # Enroll action (must have course_user_id > 0)
    if course_user_id > 0:
        cu = db.get(CourseUser, course_user_id)
        if not cu or cu.course_id != ctx.course.id:
            raise HTTPException(status_code=404)

        # Check not already enrolled
        existing = (
            db.query(CourseRunEnrollment)
            .filter(
                CourseRunEnrollment.user_id == cu.user_id,
                CourseRunEnrollment.course_run_id == course_run_id,
            )
            .first()
        )
        if existing:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
                status_code=303,
            )
            add_flash(redirect, request, f"{cu.user.username} is already enrolled in this run.", "warning")
            return redirect

        enrollment = CourseRunEnrollment(
            user_id=cu.user_id,
            course_run_id=course_run_id,
        )
        db.add(enrollment)
        db.commit()

        title = course_run.title
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
            status_code=303,
        )
        add_flash(redirect, request, f"Enrolled {cu.user.username} in {title}.", "success")
        return redirect

    # No action specified — just show the page (redirect to GET)
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=303,
    )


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
