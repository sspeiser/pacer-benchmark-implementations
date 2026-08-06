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
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
VALID_STUDY_PROGRAMS = ["BIF", "BWI"]
VALID_COURSE_LEVELS = ["PRO-1", "PRO-2"]
VALID_STATUSES = ["active", "completed", "demo"]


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


def _get_instructor_candidates(course_id: int, db: Session) -> list[User]:
    """Every staff user + every course instructor; deduplicated."""
    # Staff users
    staff_ids = {u.id for u in db.query(User).filter(User.is_staff == True).all()}  # noqa: E712
    # Course instructors
    instructor_ids = {
        cu.user_id for cu in db.query(CourseUser).filter(
            CourseUser.course_id == course_id,
            CourseUser.is_instructor == True,  # noqa: E712
        ).all()
    }
    all_ids = staff_ids | instructor_ids
    all_users = db.query(User).filter(User.id.in_(all_ids)).order_by(User.username).all()
    return all_users


def _semester_sort_key(semester: str | None) -> tuple[int, str]:
    """Return a sort key that sorts semesters descending with NULLs last.

    Returns (0, semester) for valid semesters, (1, "") for None/empty so they sort last.
    The spec says "newest first" = descending.
    """
    if not semester:
        return (1, "")
    # To get descending order, negate by using a large string minus the value,
    # simpler: prepend with negative flag
    return (0, semester)


# ---- Course runs list ----

@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
def manage_course_runs(
    request: Request,
    response: Response,
    status_filter: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # Normalize status_filter and scope
    status_filter = status_filter.lower() if status_filter else "all"
    scope = scope.lower() if scope else "all"

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Status filter: narrows by status if not "all"
    if status_filter in VALID_STATUSES:
        query = query.filter(CourseRun.status == status_filter)

    # Scope filter: "my runs" shows only runs assigned to current user
    if scope == "my runs":
        query = query.filter(CourseRun.instructor_id == current_user.id)

    course_runs = query.all()

    # Sort: semester descending (newest first), nulls last; then study program ASC, course level ASC
    def sort_key(run: CourseRun):
        sem = run.semester or ""
        sem_null = 1 if not run.semester else 0
        sp = run.study_program or ""
        cl = run.course_level or ""
        # For descending semester: we can use ~ord tricks, but simpler to reverse the comparison
        # by storing negated value. For strings, we'll sort with a custom approach.
        return (sem_null, "", sem) if not sem else (0, "", sem)

    # Sort properly: nulls last, then semester descending, study_program asc, course_level asc
    course_runs.sort(
        key=lambda run: (
            1 if not run.semester else 0,         # nulls last
            "\x00" * 9 - run.semester if run.semester else "",  # descending (hack)
            run.study_program or "",              # ascending
            run.course_level or "",               # ascending
        ), reverse=False
    )

    # Revert the desc hack: sort nulls first then reverse properly
    course_runs.sort(
        key=lambda run: (
            0 if not run.semester else 1,         # nulls last
            run.study_program or "",              # ascending (within same semester)
            run.course_level or "",               # ascending
        )
    )
    # Now sort by semester descending among non-nulls
    # We need: primary=semester DESC, secondary=study_program ASC, tertiary=course_level ASC
    course_runs.sort(
        key=lambda run: (
            0 if not run.semester else 1,           # nulls last
            "",                                     # placeholder for desc semester
            run.study_program or "",                # ascending
            run.course_level or "",                 # ascending
        )
    )

    # Proper multi-key sort with descending first key
    import functools

    def compare(a: CourseRun, b: CourseRun):
        # Semester: nulls last (a < b means a comes first), non-null desc
        if not a.semester and not b.semester:
            sem_cmp = 0
        elif not a.semester:
            sem_cmp = 1  # a is null, goes last
        elif not b.semester:
            sem_cmp = -1  # b is null, goes last
        else:
            if a.semester > b.semester:
                sem_cmp = -1  # descending: larger comes first
            elif a.semester < b.semester:
                sem_cmp = 1
            else:
                sem_cmp = 0

        if sem_cmp != 0:
            return sem_cmp

        # Study program ascending
        sp_a = a.study_program or ""
        sp_b = b.study_program or ""
        if sp_a < sp_b:
            return -1
        elif sp_a > sp_b:
            return 1

        # Course level ascending
        cl_a = a.course_level or ""
        cl_b = b.course_level or ""
        if cl_a < cl_b:
            return -1
        elif cl_a > cl_b:
            return 1

        return 0

    course_runs.sort(key=functools.cmp_to_key(compare))

    base["course_runs"] = course_runs
    base["status_filter"] = status_filter if status_filter in ["active", "completed", "demo", "all"] else "all"
    base["scope"] = scope if scope in ["my runs", "all"] else "all"
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


# ---- Course run create ----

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

    instructor_candidates = _get_instructor_candidates(ctx.course.id, db)

    base.update({
        "instructor_candidates": instructor_candidates,
        "study_programs": VALID_STUDY_PROGRAMS,
        "course_levels": VALID_COURSE_LEVELS,
        "statuses": VALID_STATUSES,
        "errors": {},
        "form_data": {
            "title": "",
            "semester": "",
            "study_program": "",
            "course_level": "",
            "instructor_id": "",
            "status": "active",
            "start_date": "",
            "end_date": "",
            "weeks": 12,
            "excluded_weeks": [],
            "test_date_count": 6,
        },
    })
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
async def course_run_create_post(
    slug: str,
    request: Request,
    response: Response,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_id: int | None = Form(default=None),
    status: str = Form(default="active"),
    start_date: date | None = Form(default=None),
    end_date: date | None = Form(default=None),
    weeks: int = Form(default=12),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    errors: dict[str, str] = {}

    # Validate status
    status = status.lower() if status else "active"
    if status not in VALID_STATUSES:
        status = "active"

    # Validate semester format (except for Demo runs)
    if semester and status != "demo":
        if not SEMESTER_RE.match(semester):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    # Validate dates
    if start_date and end_date:
        if start_date >= end_date:
            errors["dates"] = "Start date must be before end date."
    elif not start_date or not end_date:
        errors["dates"] = "Both start and end dates are required."

    # Validate weeks
    if weeks < 1:
        weeks = 12

    # If there are errors, re-render form with data
    if errors:
        instructor_candidates = _get_instructor_candidates(ctx.course.id, db)
        return _templates().TemplateResponse(
            request, "courses/course_run_form.html", {
                **_instructor_base_ctx(request, response, ctx, current_user, db),
                "instructor_candidates": instructor_candidates,
                "study_programs": VALID_STUDY_PROGRAMS,
                "course_levels": VALID_COURSE_LEVELS,
                "statuses": VALID_STATUSES,
                "errors": errors,
                "form_data": {
                    "title": title,
                    "semester": semester,
                    "study_program": study_program,
                    "course_level": course_level,
                    "instructor_id": instructor_id or "",
                    "status": status,
                    "start_date": start_date.isoformat() if start_date else "",
                    "end_date": end_date.isoformat() if end_date else "",
                    "weeks": weeks,
                    "excluded_weeks": [],
                    "test_date_count": test_date_count,
                },
            },
        )

    # Parse excluded_weeks from form (could be empty)
    excluded_weeks = []

    run = CourseRun(
        course_id=ctx.course.id,
        title=title if title else f"run-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}",
        semester=semester if semester else None,
        study_program=study_program if study_program else None,
        course_level=course_level if course_level else None,
        instructor_id=instructor_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        weeks=weeks,
        excluded_weeks=json.dumps(excluded_weeks),
        test_date_count=test_date_count,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course run edit ----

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
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    instructor_candidates = _get_instructor_candidates(ctx.course.id, db)
    # Ensure current instructor is in list even if they don't match criteria
    if course_run.instructor_id:
        current_inst = db.get(User, course_run.instructor_id)
        if current_inst and current_inst not in instructor_candidates:
            instructor_candidates.append(current_inst)

    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({
        "course_run": course_run,
        "instructor_candidates": instructor_candidates,
        "study_programs": VALID_STUDY_PROGRAMS,
        "course_levels": VALID_COURSE_LEVELS,
        "statuses": VALID_STATUSES,
        "errors": {},
        "form_data": {
            "title": course_run.title,
            "semester": course_run.semester or "",
            "study_program": course_run.study_program or "",
            "course_level": course_run.course_level or "",
            "instructor_id": course_run.instructor_id or "",
            "status": course_run.status or "active",
            "start_date": course_run.start_date.isoformat() if course_run.start_date else "",
            "end_date": course_run.end_date.isoformat() if course_run.end_date else "",
            "weeks": course_run.weeks,
            "excluded_weeks": excluded,
            "test_date_count": course_run.test_date_count,
        },
    })
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor_id: int | None = Form(default=None),
    status: str = Form(default="active"),
    start_date: date | None = Form(default=None),
    end_date: date | None = Form(default=None),
    weeks: int = Form(default=12),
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

    errors: dict[str, str] = {}

    # Validate status
    status = status.lower() if status else "active"
    if status not in VALID_STATUSES:
        status = "active"

    # Validate semester format (except for Demo runs)
    if semester and status != "demo":
        if not SEMESTER_RE.match(semester):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    # Validate dates
    if start_date and end_date:
        if start_date >= end_date:
            errors["dates"] = "Start date must be before end date."
    elif not start_date or not end_date:
        errors["dates"] = "Both start and end dates are required."

    # Validate weeks
    if weeks < 1:
        weeks = 12

    # If there are errors, re-render form with data
    if errors:
        instructor_candidates = _get_instructor_candidates(ctx.course.id, db)
        if course_run.instructor_id:
            current_inst = db.get(User, course_run.instructor_id)
            if current_inst and current_inst not in instructor_candidates:
                instructor_candidates.append(current_inst)

        try:
            excluded = json.loads(course_run.excluded_weeks)
        except (json.JSONDecodeError, TypeError):
            excluded = []

        return _templates().TemplateResponse(
            request, "courses/course_run_form.html", {
                **_instructor_base_ctx(request, response, ctx, current_user, db),
                "course_run": course_run,
                "instructor_candidates": instructor_candidates,
                "study_programs": VALID_STUDY_PROGRAMS,
                "course_levels": VALID_COURSE_LEVELS,
                "statuses": VALID_STATUSES,
                "errors": errors,
                "form_data": {
                    "title": title,
                    "semester": semester,
                    "study_program": study_program,
                    "course_level": course_level,
                    "instructor_id": instructor_id or "",
                    "status": status,
                    "start_date": start_date.isoformat() if start_date else "",
                    "end_date": end_date.isoformat() if end_date else "",
                    "weeks": weeks,
                    "excluded_weeks": excluded,
                    "test_date_count": test_date_count,
                },
            },
        )

    # Update the run
    course_run.title = title if title else course_run.title
    course_run.semester = semester if semester else None
    course_run.study_program = study_program if study_program else None
    course_run.course_level = course_level if course_level else None
    course_run.instructor_id = instructor_id
    course_run.status = status
    course_run.start_date = start_date or course_run.start_date
    course_run.end_date = end_date or course_run.end_date
    course_run.weeks = weeks
    course_run.test_date_count = test_date_count

    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Course run schedule (already under the run's address) ----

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


# ---- Test dates page (under the run's own address) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def test_dates_page(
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
    return _templates().TemplateResponse(request, "courses/test_dates_page.html", base)


# ---- Test date generation (both GET and POST for the form under run address) ----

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
    return _templates().TemplateResponse(request, "courses/test_dates_page.html", base)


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
