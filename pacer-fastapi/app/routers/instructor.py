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

    # Get active runs where current user is the assigned instructor
    active_instructor_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.instructor_id == current_user.id,
            CourseRun.status == "active",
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
        "active_instructor_runs": active_instructor_runs,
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
    pending_requests = db.query(CourseAccessRequest).filter(CourseAccessRequest.course_id == ctx.course.id).count()
    course_run_count = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).count()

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
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)
    if status in RUN_STATUSES:
        query = query.filter(CourseRun.status == status)
    if scope == "my":
        query = query.filter(CourseRun.instructor_id == current_user.id)

    course_runs = _sort_course_runs(query.all())

    # Compute filtered enrolled counts: exclude staff users (Requirement 6a)
    # and demo-run enrollments don't affect active/completed run figures (Requirement 6b)
    def _filtered_enrollment_count(run_ids: list[int]) -> dict[int, int]:
        if not run_ids:
            return {}
        counts: dict[int, int] = {}
        enrollments = db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id.in_(run_ids)).all()
        # Get staff user ids
        staff_rows = (
            db.query(User.id)
            .filter(User.is_staff == True)  # noqa: E712
            .all()
        )
        staff_ids = {row[0] for row in staff_rows}
        for e in enrollments:
            if e.user_id not in staff_ids:
                run_id = e.course_run_id
                counts[run_id] = counts.get(run_id, 0) + 1
        # Ensure all run_ids have an entry
        for rid in run_ids:
            if rid not in counts:
                counts[rid] = 0
        return counts

    run_ids = [r.id for r in course_runs]
    enrollment_counts = _filtered_enrollment_count(run_ids)

    base.update(
        {
            "course_runs": course_runs,
            "status_filter": status if status in RUN_STATUSES else "all",
            "scope_filter": "my" if scope == "my" else "all",
            "enrollment_counts": enrollment_counts,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_new_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    if ctx.can_mutate:
        base = _run_form_ctx(base, db, ctx, None)
    base["mode"] = "create"
    base["can_mutate"] = ctx.can_mutate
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
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.can_mutate:
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    status = status if status in RUN_STATUSES else "active"

    if status != "demo" and semester.strip() and not SEMESTER_RE.match(semester.strip()):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302)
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
    ctx: CourseContext = Depends(get_course_context),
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
    if ctx.can_mutate:
        base = _run_form_ctx(base, db, ctx, course_run)
    else:
        base["course_run"] = course_run
    base["mode"] = "edit"
    base["excluded_weeks_str"] = ", ".join(str(w) for w in excluded)
    base["can_mutate"] = ctx.can_mutate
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
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.can_mutate:
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    status = status if status in RUN_STATUSES else "active"

    if status != "demo" and semester.strip() and not SEMESTER_RE.match(semester.strip()):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302)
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


# ---- Course run overview ----


@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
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
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_run_participant_overview(course_run_id)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Name", "Email", "Units", "Failed", "Next Unit", "Status"])
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.email,
                    f"{p.completed_units} / {p.total_units}",
                    p.failed_tests,
                    p.next_unit if p.next_unit else "—",
                    p.status.value.capitalize(),
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={course_run.title}-overview.csv"},
        )

    base.update({"course_run": course_run, "participants": participants})
    return _templates().TemplateResponse(request, "courses/run_overview.html", base)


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

    # Get participants enrolled in this run
    enrollments = db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id == course_run_id).all()
    enrolled_user_ids = {e.user_id for e in enrollments}

    # Only fetch available users and move candidates if user can mutate
    if ctx.can_mutate:
        # Get all participants of the course (for enrollment select)
        all_course_users = (
            db.query(CourseUser)
            .filter(
                CourseUser.course_id == ctx.course.id,
                CourseUser.is_participant == True,  # noqa: E712
            )
            .all()
        )
        available_users = [cu for cu in all_course_users if cu.user_id not in enrolled_user_ids]

        # Compute move candidate runs per user (Requirement 4)
        # For each enrolled user, find runs they are NOT already enrolled in
        all_runs = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).all()
        all_run_ids = {r.id for r in all_runs}

        # Build user_id -> set of run_ids they're enrolled in
        user_enrolled_run_ids: dict[int, set[int]] = {}
        for enrollment in enrollments:
            uid = enrollment.user_id
            if uid not in user_enrolled_run_ids:
                user_enrolled_run_ids[uid] = {
                    e.course_run_id
                    for e in (
                        db.query(CourseRunEnrollment)
                        .join(CourseRunEnrollment.course_run)
                        .filter(
                            CourseRunEnrollment.user_id == uid,
                            CourseRun.course_id == ctx.course.id,
                        )
                        .all()
                    )
                }
            else:
                # Add more if from other queries (shouldn't happen but be safe)
                pass

        move_candidate_runs: dict[int, list[CourseRun]] = {}
        for uid, enrolled_ids in user_enrolled_run_ids.items():
            # Candidate runs: all course runs minus the ones they're already in
            candidate_run_ids = all_run_ids - enrolled_ids
            candidates = [r for r in all_runs if r.id in candidate_run_ids]
            if candidates:
                move_candidate_runs[uid] = candidates
    else:
        available_users = []
        move_candidate_runs = {}

    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "available_users": available_users,
            "move_candidate_runs": move_candidate_runs,
            "moveable_user_ids": set(move_candidate_runs.keys()),
            "can_mutate": ctx.can_mutate,
        }
    )
    return _templates().TemplateResponse(request, "courses/run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments_enroll(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.can_mutate:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.id == course_user_id,
            CourseUser.course_id == ctx.course.id,
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404)

    # Check if already enrolled in this run
    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == course_run_id,
            CourseRunEnrollment.user_id == course_user.user_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Participant is already enrolled.", "error")
        return redirect

    # Count current enrollments to determine sequence
    count = db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id == course_run_id).count()

    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=count + 1,
    )
    db.add(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post(
    "/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove", response_class=HTMLResponse
)
def course_run_enrollments_remove(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.can_mutate:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.id == enrollment_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if not enrollment:
        raise HTTPException(status_code=404)

    participant_name = enrollment.user.username
    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {participant_name} from {course_run.title}.", "success")
    return redirect


@router.post(
    "/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move",
    response_class=HTMLResponse,
)
def course_run_enrollments_move(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not ctx.can_mutate:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    source_run = db.get(CourseRun, course_run_id)
    target_run = db.get(CourseRun, target_run_id)

    if not source_run or source_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.id == enrollment_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if not enrollment:
        raise HTTPException(status_code=404)

    # Check participant is not already enrolled in target run
    existing_target = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == enrollment.user_id,
            CourseRunEnrollment.course_run_id == target_run_id,
        )
        .first()
    )
    if existing_target:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Participant is already enrolled in that run.", "error")
        return redirect

    participant_name = enrollment.user.username
    user_id_to_move = enrollment.user_id  # Store before deletion

    # Remove from source run (keep all test results - they're tied to test_date not enrollment)
    db.delete(enrollment)
    db.flush()

    # Add to target run
    count = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == target_run_id)
        .count()
    )
    new_enrollment = CourseRunEnrollment(
        user_id=user_id_to_move,
        course_run=target_run,
        sequence=count + 1,
    )
    db.add(new_enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{target_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Moved {participant_name} to {target_run.title}.", "success")
    return redirect


# ---- Schedule (unchanged content, updated back link) ----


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


@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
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
        db.query(TestDate).filter(TestDate.course_run_id == course_run_id).order_by(TestDate.scheduled_at).all()
    )

    tests = ctx.course.tests

    base.update({"course_run": course_run, "existing_dates": existing_dates, "tests": tests})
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
        existing = db.query(TestDate).filter(TestDate.course_run_id == course_run_id).all()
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

    registrations = db.query(TestRegistration).filter(TestRegistration.test_date_id == test_date_id).all()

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
    db: Session, user_id: int, course_id: int
) -> Test | None:
    """Find the lowest-numbered test in the course for which the user has no passing result.

    A passing result is one where the participant attended and was graded as having passed.
    Tests that were failed, missed, or merely registered-for are not considered passed.
    """
    tests = (
        db.query(Test)
        .filter(Test.course_id == course_id)
        .order_by(Test.running_number)
        .all()
    )

    for test in tests:
        # Check if user has any passing result for this test across all registrations
        passed_result = (
            db.query(TestResult)
            .join(TestRegistration, TestResult.test_registration_id == TestRegistration.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .first()
        )
        if not passed_result:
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
        .order_by(TestRegistration.registered_at)
        .all()
    )

    # Get all participants of the course for the "add walk-in" control
    participants = (
        db.query(CourseUser)
        .join(User, CourseUser.user_id == User.id)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .order_by(User.username)
        .all()
    )

    # Get all tests of the course for test selects
    course_tests = (
        db.query(Test)
        .filter(Test.course_id == ctx.course.id)
        .order_by(Test.running_number)
        .all()
    )

    # Compute next not-yet-passed test per participant and per registered user
    def _participant_user_ids(registrations: list[TestRegistration]) -> set[int]:
        return {reg.user_id for reg in registrations}

    registered_user_ids = _participant_user_ids(registrations)
    all_user_ids = {cu.user_id for cu in participants} | registered_user_ids

    # Build next-not-yet-passed map
    next_nyp: dict[int, Test | None] = {}
    for uid in all_user_ids:
        next_nyp[uid] = _next_not_yet_passed_test(db, uid, ctx.course.id)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "participants": participants,
            "course_tests": course_tests,
            "next_nyp": next_nyp,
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

    registrations = db.query(TestRegistration).filter(TestRegistration.test_date_id == test_date_id).all()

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
                f'Percentage must be a number between 0 and 100 — "{raw}" was not saved.',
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

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302)
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect


# ---- Add walk-in participant correction ----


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

    # Parse test_id - empty string means use default (next not-yet-passed)
    target_test_id: int | None = None
    if test_id.strip():
        try:
            target_test_id = int(test_id.strip())
        except ValueError:
            pass

    # Validate the user is a participant of the course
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
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, "Participant not found in this course.", "error")
        return redirect

    # If no test chosen, use next not-yet-passed test
    if target_test_id is None:
        nyp = _next_not_yet_passed_test(db, user_id, ctx.course.id)
        if nyp is None:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
            )
            add_flash(redirect, request, "Participant has no unpassed test; you must choose one.", "error")
            return redirect
        target_test = nyp
    else:
        target_test = db.get(Test, target_test_id)
        if not target_test or target_test.course_id != ctx.course.id:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
            )
            add_flash(redirect, request, "Invalid test selected.", "error")
            return redirect

    # Check for duplicate registration (same user, same test, same date)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id == target_test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(
            redirect,
            request,
            f"{course_user.user.username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    # Create the new registration
    new_reg = TestRegistration(
        user_id=user_id,
        test_id=target_test.id,
        test_date_id=test_date_id,
    )
    db.add(new_reg)
    db.commit()

    user_name = course_user.user.username
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, f"Registered {user_name} for {target_test.title}.", "success")
    return redirect


# ---- Change registration test correction ----


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/registration/{registration_id}/change-test/")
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

    registration = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.id == registration_id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if not registration:
        raise HTTPException(status_code=404)

    # Parse test_id - empty string means use default (next not-yet-passed)
    target_test_id: int | None = None
    if test_id.strip():
        try:
            target_test_id = int(test_id.strip())
        except ValueError:
            pass

    user_id = registration.user_id
    # If no test chosen, use next not-yet-passed test
    if target_test_id is None:
        nyp = _next_not_yet_passed_test(db, user_id, ctx.course.id)
        if nyp is None:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
            )
            add_flash(redirect, request, "Participant has no unpassed test; you must choose one.", "error")
            return redirect
        target_test = nyp
    else:
        target_test = db.get(Test, target_test_id)
        if not target_test or target_test.course_id != ctx.course.id:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
            )
            add_flash(redirect, request, "Invalid test selected.", "error")
            return redirect

    # If already registered for this test on this date, that's fine - no change needed
    if registration.test_id == target_test.id:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, f"Registration is already set to {target_test.title}.", "info")
        return redirect

    # Check for duplicate: another registration for same user+test on this date
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id == target_test.id,
            TestRegistration.test_date_id == test_date_id,
            TestRegistration.id != registration_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(
            redirect,
            request,
            f"{registration.user.username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    # Change the test (score, pass/fail, attendance, and notes stay intact)
    registration.test_id = target_test.id
    db.commit()

    user_name = registration.user.username
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, f"Moved {user_name} to {target_test.title}.", "success")
    return redirect
