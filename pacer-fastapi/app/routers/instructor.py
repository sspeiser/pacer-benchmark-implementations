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
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import (
    CourseContext,
    get_course_context,
    get_current_user,
    require_course_access,
    require_instructor,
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
    User,
)
from app.services.activity import log_activity
from app.services.progress import ProgressCalculator

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")

COURSE_RUN_STATUSES = ["active", "completed", "demo"]
COURSE_RUN_STATUS_LABELS = {"active": "Active", "completed": "Completed", "demo": "Demo"}
STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

ENROLLMENT_CHANGE_DENIED = "Only instructors can change enrollments."


def _can_manage_enrollments(ctx: CourseContext, user: User) -> bool:
    return ctx.is_instructor or user.is_staff


def _instructor_candidates(
    db: Session, course: Course, current_instructor: User | None = None
) -> list[User]:
    staff_users = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    instructor_ids = {
        uid
        for (uid,) in db.query(CourseUser.user_id).filter(
            CourseUser.course_id == course.id, CourseUser.is_instructor == True  # noqa: E712
        )
    }
    course_instructors = (
        db.query(User).filter(User.id.in_(instructor_ids)).all() if instructor_ids else []
    )

    candidates = {u.id: u for u in staff_users}
    for u in course_instructors:
        candidates[u.id] = u
    if current_instructor is not None:
        candidates[current_instructor.id] = current_instructor

    return sorted(candidates.values(), key=lambda u: u.username)


def _parse_excluded_weeks(raw: str) -> list[int]:
    weeks: list[int] = []
    for token in raw.replace(",", " ").split():
        try:
            weeks.append(int(token))
        except ValueError:
            continue
    return weeks


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


def _render(request: Request, name: str, context: dict) -> HTMLResponse:
    """Render a template, actually clearing the flash cookie on the returned response.

    A `response: Response` dependency mutated earlier in the request (e.g. via
    get_and_clear_flash) is discarded once a route returns a different Response
    object such as this TemplateResponse, so the cookie deletion has to be applied
    here, on the object that is actually returned.
    """
    resp = _templates().TemplateResponse(request, name, context)
    if context.get("messages"):
        resp.delete_cookie("flash")
    return resp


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


def _enrollment_manage_ctx(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
) -> dict:
    """Base template context for pages that allow viewing by any course
    member but restrict enroll/move/remove/create/edit controls to
    instructors and staff.
    """
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    can_manage = _can_manage_enrollments(ctx, current_user)
    base["can_manage"] = can_manage
    if not can_manage:
        base["messages"].append({"type": "error", "message": ENROLLMENT_CHANGE_DENIED})
    return base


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
    return _render(request, "courses/instructor_dashboard.html", base)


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
    return _render(request, "courses/participant_overview.html", base)


# ---- Student detail ----

@router.get("/{slug}/instructor/students/{user_id}/", response_class=HTMLResponse)
def student_detail(
    slug: str,
    user_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = db.get(User, user_id)
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.user_id == user_id,
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not student or not course_user:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    participant_info = calc.get_participant_info(student)
    enrollments = calc.get_enrollments_for_user(student.id)

    unit_infos = calc.get_unit_progress_for_user(student.id)
    finished_units = [ui for ui in unit_infos if ui.progress and ui.progress.finished_at]
    in_progress_units = [
        ui for ui in unit_infos if ui.progress and ui.progress.started_at and not ui.progress.finished_at
    ]

    sittings = calc.get_test_sittings_for_user(student.id)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "student": student,
            "participant_info": participant_info,
            "enrollments": enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "sittings": sittings,
            "status_labels": COURSE_RUN_STATUS_LABELS,
        }
    )
    return _render(request, "courses/student_detail.html", base)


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
    return _render(request, "courses/manage_access_requests.html", base)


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
    return _render(request, "courses/manage_participants.html", base)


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

@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def course_run_list(
    request: Request,
    response: Response,
    status: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    status_filter = status if status in COURSE_RUN_STATUSES else "all"
    scope_filter = scope if scope == "mine" else "all"

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)
    if status_filter != "all":
        query = query.filter(CourseRun.status == status_filter)
    if scope_filter == "mine":
        query = query.filter(CourseRun.instructor_id == current_user.id)
    course_runs = query.all()

    # Sort: semester descending (unset last), then study program asc, then course level asc.
    # Stable sorts applied from least to most significant key.
    course_runs = sorted(course_runs, key=lambda r: r.course_level or "")
    course_runs = sorted(course_runs, key=lambda r: r.study_program or "")
    with_semester = [r for r in course_runs if r.semester]
    without_semester = [r for r in course_runs if not r.semester]
    with_semester.sort(key=lambda r: r.semester or "", reverse=True)
    course_runs = with_semester + without_semester

    # Enrolled counts exclude staff-role users: they are never genuine
    # participants and must not inflate a run's Enrolled figure.
    enrolled_counts: dict[int, int] = {
        row[0]: row[1]
        for row in (
            db.query(CourseRunEnrollment.course_run_id, func.count(CourseRunEnrollment.id))
            .join(CourseRunEnrollment.user)
            .join(CourseRunEnrollment.course_run)
            .filter(CourseRun.course_id == ctx.course.id, User.is_staff == False)  # noqa: E712
            .group_by(CourseRunEnrollment.course_run_id)
            .all()
        )
    }

    base.update(
        {
            "course_runs": course_runs,
            "status_filter": status_filter,
            "scope_filter": scope_filter,
            "status_labels": COURSE_RUN_STATUS_LABELS,
            "enrolled_counts": enrolled_counts,
        }
    )
    return _render(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_create_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _enrollment_manage_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": None,
            "form_heading": "Create course run",
            "form_action": f"/courses/{ctx.course.slug}/instructor/courseruns/new/",
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "statuses": COURSE_RUN_STATUSES,
            "status_labels": COURSE_RUN_STATUS_LABELS,
            "instructor_candidates": _instructor_candidates(db, ctx.course),
            "excluded_weeks_str": "",
        }
    )
    return _render(request, "courses/course_run_form.html", base)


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
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302)
        add_flash(redirect, request, ENROLLMENT_CHANGE_DENIED, "error")
        return redirect

    status_norm = status.lower() if status.lower() in COURSE_RUN_STATUSES else "active"
    semester = semester.strip()

    if status_norm != "demo" and semester and not SEMESTER_RE.match(semester):
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302)
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    instructor_id: int | None = int(instructor) if instructor.strip() else None

    run = CourseRun(
        course_id=ctx.course.id,
        title=title,
        semester=semester or None,
        study_program=study_program.strip() or None,
        course_level=course_level.strip() or None,
        instructor_id=instructor_id,
        status=status_norm,
        start_date=datetime.strptime(start_date, "%Y-%m-%d").date(),
        end_date=datetime.strptime(end_date, "%Y-%m-%d").date(),
        weeks=weeks,
        excluded_weeks=json.dumps(_parse_excluded_weeks(excluded_weeks)),
        test_date_count=test_date_count,
    )
    db.add(run)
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
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _enrollment_manage_ctx(request, response, ctx, current_user, db)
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
            "form_heading": "Edit course run",
            "form_action": f"/courses/{ctx.course.slug}/instructor/courseruns/{course_run.id}/edit/",
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "statuses": COURSE_RUN_STATUSES,
            "status_labels": COURSE_RUN_STATUS_LABELS,
            "instructor_candidates": _instructor_candidates(db, ctx.course, course_run.instructor),
            "excluded_weeks_str": ", ".join(str(w) for w in excluded),
        }
    )
    return _render(request, "courses/course_run_form.html", base)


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
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, ENROLLMENT_CHANGE_DENIED, "error")
        return redirect

    status_norm = status.lower() if status.lower() in COURSE_RUN_STATUSES else "active"
    semester = semester.strip()

    if status_norm != "demo" and semester and not SEMESTER_RE.match(semester):
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, "Semester must look like 2026-WS or 2026-SS.", "error")
        return redirect

    course_run.title = title
    course_run.semester = semester or None
    course_run.study_program = study_program.strip() or None
    course_run.course_level = course_level.strip() or None
    course_run.instructor_id = int(instructor) if instructor.strip() else None
    course_run.status = status_norm
    course_run.start_date = datetime.strptime(start_date, "%Y-%m-%d").date()
    course_run.end_date = datetime.strptime(end_date, "%Y-%m-%d").date()
    course_run.weeks = weeks
    course_run.excluded_weeks = json.dumps(_parse_excluded_weeks(excluded_weeks))
    course_run.test_date_count = test_date_count
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_participant_overview_for_run(course_run_id)

    # Next-test summary: for each course test, how many of this run's
    # participants have it as their next test, and how many of those are on
    # a second-or-later try (i.e. have at least one failed sitting of it).
    next_test_summary = []
    for test in ctx.course.tests:
        up_next = [p for p in participants if p.next_test and p.next_test.id == test.id]
        second_or_later = sum(1 for p in up_next if p.open_failures)
        next_test_summary.append(
            {"test": test, "up_next": len(up_next), "second_or_later": second_or_later}
        )

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Name",
                "Course Runs",
                "Email",
                "Completed Units",
                "Total Units",
                "Passed Tests",
                "Total Tests",
                "Test Failures",
                "Open Failures",
                "Days Since Last Attended",
                "Registered Ahead",
                "Status",
            ]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.course_run_count,
                    p.email,
                    p.completed_units,
                    p.total_units,
                    p.passed_tests,
                    p.total_tests,
                    p.total_test_failures,
                    p.open_failures if p.open_failures is not None else "",
                    p.days_since_last_attended if p.days_since_last_attended is not None else "",
                    "Yes" if p.has_upcoming_registration else "",
                    p.status.label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename={slug}-courserun-{course_run_id}-overview.csv"
            },
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "status_labels": COURSE_RUN_STATUS_LABELS,
            "next_test_summary": next_test_summary,
        }
    )
    return _render(request, "courses/course_run_overview.html", base)


# ---- Course run enrollments ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments_get(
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

    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    query = db.query(CourseUser).filter(
        CourseUser.course_id == ctx.course.id,
        CourseUser.is_participant == True,  # noqa: E712
    )
    if enrolled_user_ids:
        query = query.filter(~CourseUser.user_id.in_(enrolled_user_ids))
    available_course_users = query.order_by(CourseUser.granted_at).all()

    # For each enrolled participant, the runs of this course they are not
    # already in (never the current run, never one they already hold).
    all_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.title)
        .all()
    )
    other_enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id.in_(enrolled_user_ids),
            CourseRun.course_id == ctx.course.id,
        )
        .all()
        if enrolled_user_ids
        else []
    )
    taken_run_ids_by_user: dict[int, set[int]] = {}
    for e in other_enrollments:
        taken_run_ids_by_user.setdefault(e.user_id, set()).add(e.course_run_id)

    candidate_runs_by_enrollment_id = {
        e.id: [r for r in all_runs if r.id not in taken_run_ids_by_user.get(e.user_id, set())]
        for e in enrollments
    }

    base = _enrollment_manage_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "available_course_users": available_course_users,
            "candidate_runs_by_enrollment_id": candidate_runs_by_enrollment_id,
        }
    )
    return _render(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/enroll")
async def course_run_enrollments_enroll(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"

    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, ENROLLMENT_CHANGE_DENIED, "error")
        return redirect

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, "Already enrolled in this run.", "warning")
        return redirect

    existing_count = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRun.course_id == ctx.course.id,
        )
        .count()
    )
    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=existing_count + 1,
    )
    db.add(enrollment)
    db.commit()

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove")
async def course_run_enrollments_remove(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"

    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, ENROLLMENT_CHANGE_DENIED, "error")
        return redirect

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    username = enrollment.user.username
    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move")
async def course_run_enrollments_move(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_access),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    redirect_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"

    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, ENROLLMENT_CHANGE_DENIED, "error")
        return redirect

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    if target_run.id == course_run.id:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, "Already enrolled in this run.", "warning")
        return redirect

    already = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == enrollment.user_id,
            CourseRunEnrollment.course_run_id == target_run_id,
        )
        .first()
    )
    if already:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(redirect, request, "Already enrolled in this run.", "warning")
        return redirect

    username = enrollment.user.username
    enrollment.course_run_id = target_run_id
    db.commit()

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, f"Moved {username} to {target_run.title}.", "success")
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
    return _render(request, "courses/course_run_schedule.html", base)


# ---- Test dates (listing + generation) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_testdates_get(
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
    return _render(request, "courses/course_run_testdates.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/")
async def course_run_testdates_post(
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
        .join(CourseUser.user)
        .filter(CourseUser.course_id == ctx.course.id, CourseUser.is_participant == True)  # noqa: E712
        .order_by(User.username)
        .all()
    )

    calc = ProgressCalculator(db, ctx.course)
    relevant_user_ids = {cu.user_id for cu in course_users} | {reg.user_id for reg in registrations}
    next_test_by_user_id = {
        user_id: calc.get_next_not_yet_passed_test(user_id) for user_id in relevant_user_ids
    }

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "course_users": course_users,
            "tests": ctx.course.tests,
            "next_test_by_user_id": next_test_by_user_id,
        }
    )
    return _render(request, "courses/record_test_results.html", base)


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

        score: float | None = reg.result.score if reg.result else None
        if not score_str:
            score = None
        else:
            try:
                parsed_score = float(score_str)
            except ValueError:
                errors.append(f"Score for {reg.user.full_name}: '{score_str}' is not a number, not saved.")
            else:
                if parsed_score < 0 or parsed_score > 100:
                    errors.append(
                        f"Score for {reg.user.full_name} must be between 0 and 100 (got {score_str}), not saved."
                    )
                else:
                    score = parsed_score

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


def _resolve_test(
    db: Session, ctx: CourseContext, calc: ProgressCalculator, user_id: int, test_id: str
) -> Test | None:
    """Resolve the target test from a possibly-empty form field.

    An empty selection means "use the participant's next not-yet-passed
    test"; returns None if that default can't be applied (no such test),
    signalling the caller to ask the instructor to choose explicitly.
    """
    if test_id.strip():
        test = db.get(Test, int(test_id))
        if not test or test.course_id != ctx.course.id:
            raise HTTPException(status_code=404)
        return test
    return calc.get_next_not_yet_passed_test(user_id)


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add-participant")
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

    redirect_url = f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"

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

    calc = ProgressCalculator(db, ctx.course)
    test = _resolve_test(db, ctx, calc, user_id, test_id)
    if not test:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(
            redirect,
            request,
            f"{course_user.user.username} has no next not-yet-passed test; choose a test explicitly.",
            "error",
        )
        return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(
            redirect,
            request,
            f"{course_user.user.username} is already registered for {test.title} on this date.",
            "warning",
        )
        return redirect

    reg = TestRegistration(user_id=user_id, test_id=test.id, test_date_id=test_date_id)
    db.add(reg)
    db.commit()

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, f"Registered {course_user.user.username} for {test.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/{registration_id}/change-test")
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

    redirect_url = f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"

    reg = db.get(TestRegistration, registration_id)
    if not reg or reg.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    calc = ProgressCalculator(db, ctx.course)
    test = _resolve_test(db, ctx, calc, reg.user_id, test_id)
    if not test:
        redirect = RedirectResponse(url=redirect_url, status_code=302)
        add_flash(
            redirect,
            request,
            f"{reg.user.username} has no next not-yet-passed test; choose a test explicitly.",
            "error",
        )
        return redirect

    if test.id != reg.test_id:
        existing = (
            db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == reg.user_id,
                TestRegistration.test_id == test.id,
                TestRegistration.test_date_id == test_date_id,
                TestRegistration.id != reg.id,
            )
            .first()
        )
        if existing:
            redirect = RedirectResponse(url=redirect_url, status_code=302)
            add_flash(
                redirect,
                request,
                f"{reg.user.username} is already registered for {test.title} on this date.",
                "warning",
            )
            return redirect

    reg.test_id = test.id
    db.commit()

    redirect = RedirectResponse(url=redirect_url, status_code=302)
    add_flash(redirect, request, f"Moved {reg.user.username} to {test.title}.", "success")
    return redirect
