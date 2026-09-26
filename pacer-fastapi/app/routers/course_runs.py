"""Course Run identity management – list, create, edit pages for instructors."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import CourseContext, get_course_context, get_current_user, require_instructor
from app.models import CourseRun, CourseUser, User

router = APIRouter(prefix="/courses", tags=["course-runs"])

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


# ---- GET /instructor/courseruns ---- list page with sorting & filtering

@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
def course_runs_list(
    slug: str,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)

    # Filters from query string
    status_filter = request.query_params.get("status", "")
    scope_filter = request.query_params.get("scope", "")

    runs_query = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
    )

    if status_filter:
        runs_query = runs_query.filter(CourseRun.status == status_filter)

    if scope_filter == "missing":
        # Runs with at least one NULL identity field
        runs_query = runs_query.filter(
            (CourseRun.semester.is_(None))
            | (CourseRun.study_program.is_(None))
            | (CourseRun.course_level.is_(None))
            | (CourseRun.instructor_id.is_(None))
        )

    # Sorting: semester DESC, study_program ASC, course_level ASC
    runs = (
        runs_query
        .order_by(
            CourseRun.semester.desc().nullslast(),
            CourseRun.study_program.asc().nullslast(),
            CourseRun.course_level.asc().nullslast(),
        )
        .all()
    )

    return _templates().TemplateResponse(
        request,
        "courses/manage_course_runs.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "course_runs": runs,
            "messages": messages,
            "csrf_token": csrf_token,
            "status_filter": status_filter,
            "scope_filter": scope_filter,
        },
    )


# ---- POST /instructor/courseruns/create ----

@router.post("/{slug}/instructor/courseruns/create")
def course_run_create(
    slug: str,
    request: Request,
    csrf_token: str = Form(...),
    title: str = Form(...),
    semester: str | None = Form(None),
    study_program: str | None = Form(None),
    course_level: str | None = Form(None),
    instructor: int | None = Form(None),   # form sends integer id
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Validate semester when status is not demo
    if status != "demo" and (semester or "").strip():
        if not SEMESTER_RE.match(semester.strip()):
            redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/create", status_code=302)
            add_flash(redirect, request, "Semester must be in the format YYYY-SS or YYYY-WS.", "error")
            return redirect

    from datetime import date as date_type
    try:
        sd = date_type.fromisoformat(start_date)
        ed = date_type.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/create", status_code=302)
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    run = CourseRun(
        course_id=ctx.course.id,
        title=title.strip(),
        semester=(semester or "").strip() or None,
        study_program=(study_program or "").strip() or None,
        course_level=(course_level or "").strip() or None,
        instructor_id=instructor if instructor else None,
        status=status,
        start_date=sd,
        end_date=ed,
    )
    db.add(run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns", status_code=302)
    add_flash(redirect, request, f"Course run \"{run.title}\" created.", "success")
    return redirect


# ---- GET /instructor/courseruns/create ---- create form

@router.get("/{slug}/instructor/courseruns/create", response_class=HTMLResponse)
def course_run_create_get(
    slug: str,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)

    # Instructor candidates: staff users + course instructors
    instructor_candidates = (
        db.query(User)
        .distinct()
        .filter(
            (User.is_staff == True) | (  # noqa: E712
                User.id.in_(
                    db.query(CourseUser.user_id)
                    .filter(CourseUser.course_id == ctx.course.id, CourseUser.is_instructor == True)  # noqa: E712
                )
            ),
        )
        .order_by(User.full_name.asc())
        .all()
    )

    return _templates().TemplateResponse(
        request,
        "courses/course_run_form.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "messages": messages,
            "csrf_token": csrf_token,
            "instructor_candidates": instructor_candidates,
            "mode": "create",
        },
    )


# ---- GET /instructor/courseruns/<id>/edit ---- edit form

@router.get("/{slug}/instructor/courseruns/{run_id}/edit", response_class=HTMLResponse)
def course_run_edit_get(
    slug: str,
    run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)

    run = (
        db.query(CourseRun)
        .filter(CourseRun.id == run_id, CourseRun.course_id == ctx.course.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Course run not found")

    # Instructor candidates: staff users + course instructors
    instructor_candidates = (
        db.query(User)
        .distinct()
        .filter(
            (User.is_staff == True) | (  # noqa: E712
                User.id.in_(
                    db.query(CourseUser.user_id)
                    .filter(CourseUser.course_id == ctx.course.id, CourseUser.is_instructor == True)  # noqa: E712
                )
            ),
        )
        .order_by(User.full_name.asc())
        .all()
    )

    return _templates().TemplateResponse(
        request,
        "courses/course_run_form.html",
        {
            "request": request,
            "current_user": current_user,
            "course": ctx.course,
            "ctx": ctx,
            "messages": messages,
            "csrf_token": csrf_token,
            "instructor_candidates": instructor_candidates,
            "mode": "edit",
            "run": run,
        },
    )


# ---- POST /instructor/courseruns/<id>/edit ----

@router.post("/{slug}/instructor/courseruns/{run_id}/edit")
def course_run_edit(
    slug: str,
    run_id: int,
    request: Request,
    csrf_token: str = Form(...),
    title: str = Form(...),
    semester: str | None = Form(None),
    study_program: str | None = Form(None),
    course_level: str | None = Form(None),
    instructor: int | None = Form(None),
    status: str = Form("active"),
    start_date: str = Form(...),
    end_date: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    run = (
        db.query(CourseRun)
        .filter(CourseRun.id == run_id, CourseRun.course_id == ctx.course.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Course run not found")

    # Validate semester when status is not demo
    if status != "demo" and (semester or "").strip():
        if not SEMESTER_RE.match(semester.strip()):
            redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/{run_id}/edit", status_code=302)
            add_flash(redirect, request, "Semester must be in the format YYYY-SS or YYYY-WS.", "error")
            return redirect

    from datetime import date as date_type
    try:
        sd = date_type.fromisoformat(start_date)
        ed = date_type.fromisoformat(end_date)
    except ValueError:
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/{run_id}/edit", status_code=302)
        add_flash(redirect, request, "Invalid date format.", "error")
        return redirect

    run.title = title.strip()
    run.semester = (semester or "").strip() or None
    run.study_program = (study_program or "").strip() or None
    run.course_level = (course_level or "").strip() or None
    run.instructor_id = instructor if instructor else None
    run.status = status
    run.start_date = sd
    run.end_date = ed
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns", status_code=302)
    add_flash(redirect, request, f"Course run \"{run.title}\" updated.", "success")
    return redirect
