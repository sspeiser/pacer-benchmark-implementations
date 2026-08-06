from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import can_manage_course_runs, CourseContext, get_course_context, get_current_user, require_instructor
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
    active_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.instructor_id == current_user.id,
            CourseRun.status == "active",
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
        "instructor_active_runs": active_runs,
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
            ["Name", "Email", "Pace", "Completed Units", "Total Units", "Passed Tests", "Total Tests", "Failed", "Status"]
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

@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
@router.get("/{slug}/instructor/courseruns", response_class=HTMLResponse)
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
    if status in {"active", "completed", "demo"}:
        query = query.filter(CourseRun.status == status)
    else:
        status = "all"
    if scope == "mine":
        query = query.filter(CourseRun.instructor_id == current_user.id)
    else:
        scope = "all"
    course_runs = query.order_by(
        CourseRun.semester.is_(None), CourseRun.semester.desc(),
        CourseRun.study_program, CourseRun.course_level,
    ).all()
    # Enrollment totals are progression figures: neither staff accounts nor
    # enrollments in Demo runs are included.
    enrolled_counts = {
        run.id: (
            0 if run.status == "demo" else db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(CourseRunEnrollment.course_run_id == run.id, User.is_staff == False)  # noqa: E712
            .count()
        )
        for run in course_runs
    }
    base.update({
        "course_runs": course_runs,
        "enrolled_counts": enrolled_counts,
        "selected_status": status,
        "selected_scope": scope,
    })
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


def _run_instructors(db: Session, course_id: int, assigned_id: int | None = None) -> list[User]:
    query = db.query(User).outerjoin(
        CourseUser, and_(CourseUser.user_id == User.id, CourseUser.course_id == course_id)
    ).filter(or_(User.is_staff == True, CourseUser.is_instructor == True))  # noqa: E712
    if assigned_id is not None:
        query = query.union(db.query(User).filter(User.id == assigned_id))
    return query.order_by(User.username, User.email).all()


def _run_form_context(base: dict, db: Session, course_id: int, run: CourseRun | None = None) -> dict:
    base.update({"run": run, "instructors": _run_instructors(db, course_id, run.instructor_id if run else None)})
    return base


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(request: Request, response: Response, ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _templates().TemplateResponse(request, "courses/course_run_form.html", _run_form_context(_instructor_base_ctx(request, response, ctx, current_user, db), db, ctx.course.id))


def _apply_run_form(run: CourseRun, title: str, semester: str, study_program: str, course_level: str, instructor: str, status: str, start_date: str, end_date: str, weeks: int, excluded_weeks: str, test_date_count: int, db: Session, course_id: int) -> str | None:
    if status not in {"active", "completed", "demo"}:
        status = "active"
    if status != "demo" and semester and not re.fullmatch(r"\d{4}-(SS|WS)", semester):
        return "Semester must look like 2026-WS or 2026-SS."
    try:
        run.start_date = datetime.strptime(start_date, "%Y-%m-%d").date()
        run.end_date = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        return "Invalid date format."
    candidates = {user.id for user in _run_instructors(db, course_id, run.instructor_id)}
    instructor_id: int | None = None
    if instructor:
        try:
            instructor_id = int(instructor)
        except ValueError:
            # Accepting the username as well makes the control usable by
            # ordinary HTML clients while its label remains the username.
            selected_user = db.query(User).filter(User.username == instructor).first()
            instructor_id = selected_user.id if selected_user else None
    if instructor_id not in candidates:
        instructor_id = None
    try:
        excluded = [int(item.strip()) for item in excluded_weeks.split(",") if item.strip()]
    except ValueError:
        excluded = []
    run.title, run.semester = title, semester or None
    run.study_program = study_program if study_program in {"BIF", "BWI"} else None
    run.course_level = course_level if course_level in {"PRO-1", "PRO-2"} else None
    run.instructor_id, run.status = instructor_id, status
    run.weeks, run.excluded_weeks, run.test_date_count = weeks, json.dumps(excluded), test_date_count
    return None


@router.post("/{slug}/instructor/courseruns/new/")
def create_course_run_post(slug: str, request: Request, title: str = Form(...), semester: str = Form(default=""), study_program: str = Form(default=""), course_level: str = Form(default=""), instructor: str = Form(default=""), status: str = Form(default="active"), start_date: str = Form(...), end_date: str = Form(...), weeks: int = Form(default=12), excluded_weeks: str = Form(default=""), test_date_count: int = Form(default=6), csrf_token: str = Form(...), ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_csrf_token(request, csrf_token): raise HTTPException(status_code=403)
    run = CourseRun(course_id=ctx.course.id, title=title, start_date=datetime.now().date(), end_date=datetime.now().date())
    error = _apply_run_form(run, title, semester, study_program, course_level, instructor, status, start_date, end_date, weeks, excluded_weeks, test_date_count, db, ctx.course.id)
    if error:
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/new/", status_code=303); add_flash(redirect, request, error, "error"); return redirect
    db.add(run); db.commit()
    redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/", status_code=303); add_flash(redirect, request, "Course run created.", "success"); return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_course_run_get(slug: str, course_run_id: int, request: Request, response: Response, ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id: raise HTTPException(status_code=404)
    return _templates().TemplateResponse(request, "courses/course_run_form.html", _run_form_context(_instructor_base_ctx(request, response, ctx, current_user, db), db, ctx.course.id, run))


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
def edit_course_run_post(slug: str, course_run_id: int, request: Request, title: str = Form(...), semester: str = Form(default=""), study_program: str = Form(default=""), course_level: str = Form(default=""), instructor: str = Form(default=""), status: str = Form(default="active"), start_date: str = Form(...), end_date: str = Form(...), weeks: int = Form(default=12), excluded_weeks: str = Form(default=""), test_date_count: int = Form(default=6), csrf_token: str = Form(...), ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_csrf_token(request, csrf_token): raise HTTPException(status_code=403)
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != ctx.course.id: raise HTTPException(status_code=404)
    error = _apply_run_form(run, title, semester, study_program, course_level, instructor, status, start_date, end_date, weeks, excluded_weeks, test_date_count, db, ctx.course.id)
    if error:
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=303); add_flash(redirect, request, error, "error"); return redirect
    db.commit()
    redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/", status_code=303); add_flash(redirect, request, "Course run updated.", "success"); return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/schedule/", response_class=HTMLResponse)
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


# ---- Course run overview and enrollments ----


def _course_run_or_404(db: Session, course_id: int, course_run_id: int) -> CourseRun:
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != course_id:
        raise HTTPException(status_code=404)
    return course_run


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
    course_run = _course_run_or_404(db, ctx.course.id, course_run_id)
    # Demo enrollments are deliberately invisible to progression views.
    user_ids = [] if course_run.status == "demo" else [e.user_id for e in course_run.enrollments]
    participants = ProgressCalculator(db, ctx.course).get_participant_overview(user_ids)
    next_test_summary = []
    for test in ctx.course.tests:
        up_next = [participant for participant in participants if participant.next_test_id == test.id]
        next_test_summary.append(
            {
                "test": test,
                "up_next": len(up_next),
                "second_or_later": sum(
                    participant.open_failures is not None and participant.open_failures > 0
                    for participant in up_next
                ),
            }
        )

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Name", "Email", "Completed Units", "Total Units", "Passed Tests", "Total Tests", "Test failures", "Open failures", "Days since last attended", "Registered ahead", "Status"])
        for participant in participants:
            writer.writerow([participant.full_name, participant.email, participant.completed_units, participant.total_units, participant.passed_tests, participant.total_tests, participant.total_test_failures, participant.open_failures if participant.open_failures is not None else "—", participant.days_since_last_attended if participant.days_since_last_attended is not None else "—", "✓" if participant.registered_ahead else "", participant.status.value])
        return StreamingResponse(io.BytesIO(output.getvalue().encode()), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={slug}-{course_run.id}-overview.csv"})
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({"course_run": course_run, "participants": participants, "next_test_summary": next_test_summary})
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


@router.get("/{slug}/instructor/participants/{user_id}/", response_class=HTMLResponse)
def participant_detail(
    slug: str,
    user_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Show an instructor the participant's complete history in this course."""
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.user_id == user_id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404)

    calculator = ProgressCalculator(db, ctx.course)
    participant = next(
        iter(calculator.get_participant_overview([user_id])),
        None,
    )
    if participant is None:
        raise HTTPException(status_code=404)

    enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRun.course_id == ctx.course.id,
        )
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )
    unit_progress = (
        db.query(UnitProgress)
        .join(UnitProgress.unit)
        .filter(
            UnitProgress.user_id == user_id,
            Unit.course_id == ctx.course.id,
            or_(UnitProgress.started_at.is_not(None), UnitProgress.finished_at.is_not(None)),
        )
        .order_by(UnitProgress.finished_at.is_(None), UnitProgress.unit_id)
        .all()
    )
    # Registrations, unlike headline progression figures, include every
    # sitting in the course, including those from a demo run.
    registrations = (
        db.query(TestRegistration)
        .join(TestRegistration.test)
        .join(TestRegistration.test_date)
        .join(TestDate.course_run)
        .filter(TestRegistration.user_id == user_id, Test.course_id == ctx.course.id)
        .order_by(TestDate.scheduled_at, TestRegistration.id)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "participant": participant,
        "student": course_user.user,
        "enrollments": enrollments,
        "unit_progress": unit_progress,
        "registrations": registrations,
    })
    return _templates().TemplateResponse(request, "courses/participant_detail.html", base)


@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not ctx.has_course_access and not current_user.is_staff:
        raise HTTPException(status_code=403)
    course_run = _course_run_or_404(db, ctx.course.id, course_run_id)
    enrolled_ids = [enrollment.user_id for enrollment in course_run.enrollments]
    available_participants = db.query(CourseUser).filter(
        CourseUser.course_id == ctx.course.id,
        CourseUser.is_participant == True,  # noqa: E712
        ~CourseUser.user_id.in_(enrolled_ids),
    ).all()
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    all_runs = (
        db.query(CourseRun)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRun.start_date)
        .all()
    )
    move_candidates = {
        enrollment.id: [
            run for run in all_runs
            if run.id not in {
                item.course_run_id for item in db.query(CourseRunEnrollment)
                .filter(CourseRunEnrollment.user_id == enrollment.user_id).all()
            }
        ]
        for enrollment in course_run.enrollments
    }
    base.update({
        "course_run": course_run,
        "available_participants": available_participants,
        "move_candidates": move_candidates,
        "can_manage_enrollments": can_manage_course_runs(ctx, current_user),
    })
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
def enroll_participant_in_run(
    slug: str, course_run_id: int, request: Request, course_user_id: int = Form(...), csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403)
    if not can_manage_course_runs(ctx, current_user):
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=303)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect
    course_run = _course_run_or_404(db, ctx.course.id, course_run_id)
    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id or not course_user.is_participant:
        raise HTTPException(status_code=404)
    if not db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id == course_run.id, CourseRunEnrollment.user_id == course_user.user_id).first():
        count = db.query(CourseRunEnrollment).filter(CourseRunEnrollment.user_id == course_user.user_id).count()
        db.add(CourseRunEnrollment(user_id=course_user.user_id, course_run_id=course_run.id, sequence=count + 1))
        db.commit()
        message = f"Enrolled {course_user.user.username} in {course_run.title}."
    else:
        message = f"{course_user.user.username} is already enrolled in {course_run.title}."
    redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run.id}/enrollments/", status_code=303)
    add_flash(redirect, request, message, "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove")
def remove_participant_from_run(
    slug: str, course_run_id: int, enrollment_id: int, request: Request, csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403)
    if not can_manage_course_runs(ctx, current_user):
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=303)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect
    course_run = _course_run_or_404(db, ctx.course.id, course_run_id)
    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run.id:
        raise HTTPException(status_code=404)
    username = enrollment.user.username
    db.delete(enrollment)
    db.commit()
    redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run.id}/enrollments/", status_code=303)
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move")
def move_participant_to_run(
    slug: str, course_run_id: int, enrollment_id: int, request: Request,
    target_run_id: int = Form(...), csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403)
    if not can_manage_course_runs(ctx, current_user):
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=303)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect
    course_run = _course_run_or_404(db, ctx.course.id, course_run_id)
    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    target_run = _course_run_or_404(db, ctx.course.id, target_run_id)
    if not enrollment or enrollment.course_run_id != course_run.id:
        raise HTTPException(status_code=404)
    already_enrolled = db.query(CourseRunEnrollment).filter(
        CourseRunEnrollment.user_id == enrollment.user_id,
        CourseRunEnrollment.course_run_id == target_run.id,
    ).first()
    if target_run.id == course_run.id or already_enrolled:
        raise HTTPException(status_code=400)
    username = enrollment.user.username
    # Reassigning the enrollment leaves registrations and their results linked
    # to their original test dates, preserving the participant's history.
    enrollment.course_run_id = target_run.id
    db.commit()
    redirect = RedirectResponse(
        f"/courses/{slug}/instructor/courseruns/{course_run.id}/enrollments/",
        status_code=303,
    )
    add_flash(redirect, request, f"Moved {username} to {target_run.title}.", "success")
    return redirect


# ---- Test date generation ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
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


@router.post("/{slug}/instructor/courseruns/{course_run_id}/testdates/")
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


def _next_not_yet_passed_test(db: Session, course: Course, user_id: int) -> Test | None:
    """Return the first course test without an attended, passing result."""
    passed_test_ids = {
        test_id
        for (test_id,) in (
            db.query(TestRegistration.test_id)
            .join(TestRegistration.result)
            .filter(
                TestRegistration.user_id == user_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .all()
        )
    }
    return next((test for test in course.tests if test.id not in passed_test_ids), None)


def _results_redirect(slug: str, test_date_id: int) -> RedirectResponse:
    return RedirectResponse(
        f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=303
    )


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

    participants = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .join(CourseUser.user)
        .order_by(User.username, User.email)
        .all()
    )
    default_test_ids = {
        participant.user_id: (
            next_test.id if (next_test := _next_not_yet_passed_test(db, ctx.course, participant.user_id)) else None
        )
        for participant in participants
    }

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "test_date": test_date,
        "registrations": registrations,
        "participants": participants,
        "tests": ctx.course.tests,
        "default_test_ids": default_test_ids,
    })
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add-participant")
def add_results_participant(
    slug: str,
    test_date_id: int,
    request: Request,
    participant_id: int = Form(...),
    test_id: str = Form(default=""),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    test_date = db.get(TestDate, test_date_id)
    participant = db.get(CourseUser, participant_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)
    if not participant or participant.course_id != ctx.course.id or not participant.is_participant:
        raise HTTPException(status_code=404)

    selected_test = db.get(Test, int(test_id)) if test_id.isdigit() else _next_not_yet_passed_test(db, ctx.course, participant.user_id)
    redirect = _results_redirect(slug, test_date_id)
    if not selected_test or selected_test.course_id != ctx.course.id:
        add_flash(redirect, request, f"Choose a test for {participant.user.username}.", "error")
        return redirect
    existing = db.query(TestRegistration).filter(
        TestRegistration.user_id == participant.user_id,
        TestRegistration.test_date_id == test_date_id,
        TestRegistration.test_id == selected_test.id,
    ).first()
    if existing:
        add_flash(redirect, request, f"{participant.user.username} is already registered for {selected_test.title} on this date.", "error")
        return redirect

    db.add(TestRegistration(user_id=participant.user_id, test_id=selected_test.id, test_date_id=test_date_id))
    db.commit()
    add_flash(redirect, request, f"Registered {participant.user.username} for {selected_test.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/{registration_id}/change-test")
def change_results_registration_test(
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
    registration = db.get(TestRegistration, registration_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)
    if not registration or registration.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    selected_test = db.get(Test, int(test_id)) if test_id.isdigit() else _next_not_yet_passed_test(db, ctx.course, registration.user_id)
    redirect = _results_redirect(slug, test_date_id)
    if not selected_test or selected_test.course_id != ctx.course.id:
        add_flash(redirect, request, f"Choose a test for {registration.user.username}.", "error")
        return redirect
    duplicate = db.query(TestRegistration).filter(
        TestRegistration.user_id == registration.user_id,
        TestRegistration.test_date_id == test_date_id,
        TestRegistration.test_id == selected_test.id,
        TestRegistration.id != registration.id,
    ).first()
    if duplicate:
        add_flash(redirect, request, f"{registration.user.username} is already registered for {selected_test.title} on this date.", "error")
        return redirect

    registration.test_id = selected_test.id
    db.commit()
    add_flash(redirect, request, f"Moved {registration.user.username}'s registration to {selected_test.title}.", "success")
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

    percentages: dict[int, float | None] = {}
    for reg in registrations:
        percentage_str = str(form.get(f"percentage_{reg.id}", "")).strip()
        if not percentage_str:
            percentages[reg.id] = None
            continue
        try:
            percentage = float(percentage_str)
        except ValueError:
            percentage = None
        if percentage is None or not math.isfinite(percentage) or not 0 <= percentage <= 100:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
            )
            add_flash(redirect, request, "Percentage must be a number between 0 and 100. Results were not saved.", "error")
            return redirect
        percentages[reg.id] = percentage

    for reg in registrations:
        attended = f"attended_{reg.id}" in form
        passed_str = form.get(f"passed_{reg.id}", "")
        notes = str(form.get(f"notes_{reg.id}", ""))

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        if reg.result:
            reg.result.attended = attended
            reg.result.percentage = percentages[reg.id]
            reg.result.passed = passed
            reg.result.notes = notes
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
        else:
            result = TestResult(
                test_registration_id=reg.id,
                attended=attended,
                percentage=percentages[reg.id],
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
