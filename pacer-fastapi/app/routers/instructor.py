from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_current_user, require_instructor
from app.models import (
    CourseAccessRequest,
    CourseRun,
    CourseUser,
    TestDate,
    TestRegistration,
    TestResult,
    User,
)
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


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


# ---- Helper: instructor candidates ----

def _get_instructor_candidates(course_id: int, db: Session) -> list[User]:
    """Every staff user + every course instructor (deduplicated)."""
    subquery = db.query(CourseUser.user_id).filter(
        CourseUser.course_id == course_id,
        CourseUser.is_instructor == True,  # noqa: E712
    ).subquery()

    candidates = (
        db.query(User)
        .filter(or_(
            User.is_staff == True,  # noqa: E712
            User.id.in_(subquery),
        ))
        .order_by(User.username)
        .all()
    )
    return candidates


def _ensure_instructor_in_candidates(
    current_instructor_id: int | None,
    candidates: list[User],
    db: Session,
) -> list[User]:
    """Ensure the currently assigned instructor is among the options."""
    if current_instructor_id is None:
        return candidates
    candidate_ids = {u.id for u in candidates}
    if current_instructor_id not in candidate_ids:
        user = db.get(User, current_instructor_id)
        if user:
            candidates.insert(0, user)
    return candidates


# ---- Course run list ----

@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def course_run_list(
    slug: str,
    request: Request,
    response: Response,
    status_filter: str | None = None,
    scope: str | None = None,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # Build query
    q = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)

    # Status filter
    if status_filter and status_filter != "all":
        q = q.filter(CourseRun.status == status_filter.lower())

    # Scope: "my" = runs assigned to current user, otherwise all
    if scope == "my":
        q = q.filter(CourseRun.instructor_id == current_user.id)

    runs = q.all()

    # Sort: semester desc (None last), study_program asc (None last), course_level asc (None last)
    def _sort_key(run):
        """Sort key: semester desc, study_program asc, course_level asc, with NULLs last."""
        has_sem = 0 if run.semester else 1
        has_prog = 0 if run.study_program else 1
        has_lvl = 0 if run.course_level else 1
        return (has_sem, run.semester or "", has_prog, run.study_program or "", has_lvl, run.course_level or "")

    # Group by semester presence and value for descending semester sort
    runs_with_sem = [r for r in runs if r.semester]
    runs_no_sem = [r for r in runs if not r.semester]

    semesters_desc = sorted(set(r.semester for r in runs_with_sem), reverse=True)
    result: list[CourseRun] = []
    for sem in semesters_desc:
        group = [r for r in runs_with_sem if r.semester == sem]
        group.sort(key=_sort_key)
        result.extend(group)
    # Runs without semester sort last, sorted by study_program then course_level
    runs_no_sem.sort(key=_sort_key)
    result.extend(runs_no_sem)
    runs = result

    base.update({
        "course_runs": runs,
        "status_filter": status_filter or "all",
        "scope": scope or "all",
    })
    return _templates().TemplateResponse(request, "courses/course_run_list.html", base)


# Backward compat: redirect from non-trailing-slash to trailing-slash URL
@router.get("/{slug}/instructor/courseruns")
def course_run_list_redirect(
    slug: str,
    request: Request,
):
    query = str(request.query_params)
    url = f"/courses/{slug}/instructor/courseruns/"
    if query:
        url += "?" + query
    return RedirectResponse(url=url, status_code=301)


# ---- Course run create (GET) ----

# Also handle without trailing slash for form submissions that don't specify action
@router.get("/{slug}/instructor/courseruns/new")
def course_run_create_no_slash(slug: str, request: Request):
    query = str(request.query_params)
    url = f"/courses/{slug}/instructor/courseruns/new/"
    if query:
        url += "?" + query
    return RedirectResponse(url=url, status_code=301)


@router.post("/{slug}/instructor/courseruns/new")
async def course_run_create_post_no_slash(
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
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delegate to the trailing-slash handler."""
    return await course_run_create_post(
        slug, request, title, semester, study_program, course_level,
        instructor, status, start_date, end_date, weeks, excluded_weeks,
        test_date_count, csrf_token, ctx, current_user, db,
    )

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
    candidates = _get_instructor_candidates(ctx.course.id, db)
    base["instructor_candidates"] = candidates
    base["heading"] = "Create course run"
    base["errors"] = {}

    # Check for validation error re-render
    try:
        error_data = json.loads(request.query_params.get("_errors", "{}"))
        if isinstance(error_data, dict) and error_data.get("errors"):
            base["errors"] = error_data["errors"]
            base["form_data"] = error_data.get("form_data", {})
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_create_post(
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
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Validate semester for non-demo runs
    errors: dict[str, str] = {}
    if status.lower() != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    if errors:
        form_data = {
            "title": title,
            "semester": semester,
            "study_program": study_program,
            "course_level": course_level,
            "instructor": instructor,
            "status": status,
            "start_date": start_date,
            "end_date": end_date,
            "weeks": str(weeks),
            "test_date_count": str(test_date_count),
        }
        error_payload = json.dumps({"errors": errors, "form_data": form_data})
        redirect_url = f"/courses/{slug}/instructor/courseruns/new/?_errors={error_payload}"
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, errors.get("semester", "Validation error."), "error")
        return redirect

    # Parse instructor_id
    instructor_id: int | None = None
    if instructor.strip():
        try:
            instructor_id = int(instructor.strip())
        except ValueError:
            pass

    # Parse dates
    try:
        sd = date.fromisoformat(start_date)
        ed = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=semester.strip() or None,
        study_program=study_program or None,
        course_level=course_level or None,
        instructor_id=instructor_id,
        status=status.lower(),
        start_date=sd,
        end_date=ed,
        weeks=weeks,
        excluded_weeks=excluded_weeks,
        test_date_count=test_date_count,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/", status_code=303
    )
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course run edit ----

# Also handle without trailing slash for form submissions that don't specify action
@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit")
def course_run_edit_get_no_slash(slug: str, course_run_id: int, request: Request):
    query = str(request.query_params)
    url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/"
    if query:
        url += "?" + query
    return RedirectResponse(url=url, status_code=301)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit")
async def course_run_edit_post_no_slash(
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
    excluded_weeks: str = Form(default="[]"),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delegate to the trailing-slash handler."""
    return await course_run_edit_post(
        slug, course_run_id, request, title, semester, study_program,
        course_level, instructor, status, start_date, end_date, weeks,
        excluded_weeks, test_date_count, csrf_token, ctx, current_user, db,
    )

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

    candidates = _get_instructor_candidates(ctx.course.id, db)
    candidates = _ensure_instructor_in_candidates(course_run.instructor_id, candidates, db)
    base.update({
        "course_run": course_run,
        "instructor_candidates": candidates,
        "heading": "Edit course run",
        "errors": {},
    })

    # Check for validation error re-render
    try:
        error_data = json.loads(request.query_params.get("_errors", "{}"))
        if isinstance(error_data, dict) and error_data.get("errors"):
            base["errors"] = error_data["errors"]
            base["form_data"] = error_data.get("form_data", {})
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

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
    excluded_weeks: str = Form(default="[]"),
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

    # Validate semester for non-demo runs
    errors: dict[str, str] = {}
    if status.lower() != "demo" and semester.strip():
        if not SEMESTER_RE.match(semester.strip()):
            errors["semester"] = "Semester must look like 2026-WS or 2026-SS."

    if errors:
        form_data = {
            "title": title,
            "semester": semester,
            "study_program": study_program,
            "course_level": course_level,
            "instructor": instructor,
            "status": status,
            "start_date": start_date,
            "end_date": end_date,
            "weeks": str(weeks),
            "test_date_count": str(test_date_count),
        }
        error_payload = json.dumps({"errors": errors, "form_data": form_data})
        redirect_url = (
            f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/"
            f"?_errors={error_payload}"
        )
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, errors.get("semester", "Validation error."), "error")
        return redirect

    # Parse instructor_id
    instructor_id: int | None = None
    if instructor.strip():
        try:
            instructor_id = int(instructor.strip())
        except ValueError:
            pass

    # Parse dates
    try:
        sd = date.fromisoformat(start_date)
        ed = date.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    course_run.title = title.strip()
    course_run.semester = semester.strip() or None
    course_run.study_program = study_program or None
    course_run.course_level = course_level or None
    course_run.instructor_id = instructor_id
    course_run.status = status.lower()
    course_run.start_date = sd
    course_run.end_date = ed
    course_run.weeks = weeks
    course_run.excluded_weeks = excluded_weeks
    course_run.test_date_count = test_date_count
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/", status_code=303
    )
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Course run test dates page ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_testdates(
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

    test_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    base.update({"course_run": course_run, "test_dates": test_dates})
    return _templates().TemplateResponse(request, "courses/course_run_testdates.html", base)


# ---- Course run schedule ----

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
    writer.writerow(["Name", "Email", "Test", "Registered At", "Attended", "Score (%)", "Passed", "Notes"])
    for reg in registrations:
        result = reg.result
        score_value: float | str = ""
        if result and result.percentage is not None:
            score_value = result.percentage
        passed_value = ""
        if result and result.passed is True:
            passed_value = "Passed"
        elif result and result.passed is False:
            passed_value = "Failed"
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                "Yes" if (result and result.attended) else "No",
                score_value,
                passed_value,
                result.notes if result else "",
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

    # Check for validation error re-render data
    errors: dict[int, str] = {}
    submitted_values: dict[int, float] = {}
    try:
        error_data = json.loads(request.query_params.get("_errors", "{}"))
        if isinstance(error_data, dict) and error_data:
            # Convert string keys back to int
            errors = {int(k): v for k, v in error_data.get("errors", {}).items()}
            submitted_values = {int(k): float(v) for k, v in error_data.get("values", {}).items()}
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({"test_date": test_date, "registrations": registrations,
                 "errors": errors, "submitted_values": submitted_values})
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

    # Validate all percentage values first
    percentage_values: dict[int, float | None] = {}
    errors: dict[int, str] = {}

    for reg in registrations:
        percentage_key = f"percentage_{reg.id}"
        percentage_str = form.get(percentage_key, "")

        value: float | None = None
        if percentage_str:
            try:
                value = float(str(percentage_str))
            except ValueError:
                errors[reg.id] = "Enter a valid number"
                continue

            if value < 0 or value > 100:
                errors[reg.id] = "Score must be between 0 and 100"

        percentage_values[reg.id] = value

    # If validation errors, redirect back with submitted values for re-render
    if errors:
        error_payload = json.dumps({
            "errors": {str(k): v for k, v in errors.items()},
            "values": {str(k): v for k, v in percentage_values.items() if v is not None},
        })
        redirect_url = (
            f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"
            f"?_errors={error_payload}"
        )
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, "Please fix the errors above and try again.", "error")
        return redirect

    # All valid — save results
    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage = percentage_values.get(reg.id)
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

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
