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


@router.get("/{slug}/instructor/students/{user_id}/", response_class=HTMLResponse)
def student_detail(
    slug: str,
    user_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Show an instructor the complete, read-only history of one student."""
    user = db.get(User, user_id)
    if not user or not db.query(CourseUser).filter_by(
        user_id=user_id, course_id=ctx.course.id, is_participant=True
    ).first():
        raise HTTPException(status_code=404)

    calculator = ProgressCalculator(db, ctx.course)
    overview = next(
        (item for item in calculator.get_participant_overview() if item.user_id == user_id),
        None,
    )
    if overview is None:
        raise HTTPException(status_code=404)

    runs = (
        db.query(CourseRun)
        .join(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRun.course_id == ctx.course.id,
        )
        .order_by(CourseRun.start_date)
        .all()
    )
    enrollments = {
        enrollment.course_run_id: enrollment
        for enrollment in db.query(CourseRunEnrollment).filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRunEnrollment.course_run_id.in_([run.id for run in runs]),
        ).all()
    } if runs else {}
    unit_progress = (
        db.query(UnitProgress)
        .join(UnitProgress.unit)
        .filter(UnitProgress.user_id == user_id, UnitProgress.unit_id.in_([unit.id for unit in ctx.course.units]))
        .all()
        if ctx.course.units else []
    )
    progress_by_unit = {progress.unit_id: progress for progress in unit_progress}
    registrations = (
        db.query(TestRegistration)
        .join(TestRegistration.test)
        .join(TestRegistration.test_date)
        .join(TestDate.course_run)
        .filter(
            TestRegistration.user_id == user_id,
            Test.course_id == ctx.course.id,
            CourseRun.status != "demo",
        )
        .order_by(TestDate.scheduled_at, Test.running_number)
        .all()
    )
    _, next_test, open_failures, days_since, registered_ahead = calculator._history_test_metrics(user_id)
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "student": user,
        "overview": overview,
        "runs": runs,
        "enrollments": enrollments,
        "progress_by_unit": progress_by_unit,
        "registrations": registrations,
        "next_test": next_test,
        "open_failures": open_failures,
        "days_since": days_since,
        "registered_ahead": registered_ahead,
    })
    return _templates().TemplateResponse(request, "courses/student_detail.html", base)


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
ENROLLMENT_PERMISSION_ERROR = "Only instructors can change enrollments."


def _can_manage_enrollments(ctx: CourseContext, current_user: User) -> bool:
    return ctx.is_instructor or current_user.is_staff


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
    enrolled_counts = {
        run.id: sum(1 for e in run.enrollments if not e.user.is_staff and run.status != "demo")
        for run in course_runs
    }

    base.update(
        {
            "course_runs": course_runs,
            "enrolled_counts": enrolled_counts,
            "status_filter": status if status in RUN_STATUSES else "all",
            "scope_filter": "my" if scope == "my" else "all",
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/", response_class=HTMLResponse)
def course_run_overview(
    slug: str, course_run_id: int, request: Request, response: Response,
    format: str = "html", ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)
    participants = ProgressCalculator(db, ctx.course).get_participant_overview_for_run(course_run)
    if format == "csv":
        output = io.StringIO(); writer = csv.writer(output)
        writer.writerow([
            "Name", "Email", "Course runs", "Completed Units", "Total Units",
            "Passed Tests", "Total Tests", "Test failures", "Open failures",
            "Days since last attended", "Registered ahead", "Status",
        ])
        for p in participants:
            writer.writerow([
                p.full_name, p.email, p.course_runs, p.completed_units, p.total_units,
                p.passed_tests, p.total_tests, p.failed_tests, p.open_failures or "",
                p.days_since_last_attended if p.days_since_last_attended is not None else "",
                "✓" if p.registered_ahead else "", p.status.value,
            ])
        return StreamingResponse(io.BytesIO(output.getvalue().encode()), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={slug}-run-{course_run_id}-overview.csv"})
    summary = []
    for test in ctx.course.tests:
        up_next = [p for p in participants if p.next_test_id == test.id]
        summary.append({
            "test": test,
            "up_next": len(up_next),
            "second_plus": sum(1 for p in up_next if p.open_failures and p.open_failures > 0),
        })
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({"course_run": course_run, "participants": participants, "test_summary": summary})
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
    slug: str, course_run_id: int, request: Request, response: Response,
    ctx: CourseContext = Depends(get_course_context), current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id: raise HTTPException(status_code=404)
    enrolled_ids = {e.user_id for e in course_run.enrollments}
    participants = [cu for cu in db.query(CourseUser).join(CourseUser.user).filter(CourseUser.course_id == ctx.course.id, CourseUser.is_participant == True, User.is_staff == False).all() if cu.user_id not in enrolled_ids]
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    if not _can_manage_enrollments(ctx, current_user):
        base["messages"].append({"type": "warning", "message": ENROLLMENT_PERMISSION_ERROR})
    base["can_manage_enrollments"] = _can_manage_enrollments(ctx, current_user)
    enrollment_users = {e.user_id for e in course_run.enrollments}
    candidates_by_user: dict[int, list[CourseRun]] = {}
    for e in course_run.enrollments:
        candidates_by_user[e.user_id] = [r for r in ctx.course.course_runs if r.id != course_run.id and r.id not in {
            x.course_run_id for x in db.query(CourseRunEnrollment).filter(CourseRunEnrollment.user_id == e.user_id).all()
        }]
    base.update({"course_run": course_run, "enrollments": course_run.enrollments, "available_participants": participants, "move_options": candidates_by_user})
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
async def course_run_enroll(
    slug: str, course_run_id: int, request: Request, course_user_id: int = Form(...), csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token): raise HTTPException(status_code=403, detail="Invalid CSRF token")
    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302)
        add_flash(redirect, request, ENROLLMENT_PERMISSION_ERROR, "error")
        return redirect
    run = db.get(CourseRun, course_run_id); cu = db.get(CourseUser, course_user_id)
    if not run or run.course_id != ctx.course.id or not cu or cu.course_id != ctx.course.id: raise HTTPException(status_code=404)
    if cu.user.is_staff:
        raise HTTPException(status_code=403)
    if not db.query(CourseRunEnrollment).filter_by(course_run_id=run.id, user_id=cu.user_id).first():
        db.add(CourseRunEnrollment(course_run_id=run.id, user_id=cu.user_id, sequence=len(run.enrollments) + 1)); db.commit()
    redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{run.id}/enrollments/", status_code=302)
    add_flash(redirect, request, f"Enrolled {cu.user.username} in {run.title}.", "success"); return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move")
async def course_run_move(
    slug: str, course_run_id: int, enrollment_id: int, request: Request,
    target_run_id: int = Form(...), csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token): raise HTTPException(status_code=403, detail="Invalid CSRF token")
    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302)
        add_flash(redirect, request, ENROLLMENT_PERMISSION_ERROR, "error")
        return redirect
    source = db.get(CourseRun, course_run_id); enrollment = db.get(CourseRunEnrollment, enrollment_id); target = db.get(CourseRun, target_run_id)
    if not source or not enrollment or enrollment.course_run_id != source.id or not target or target.course_id != ctx.course.id or target.id == source.id:
        raise HTTPException(status_code=404)
    if db.query(CourseRunEnrollment).filter_by(user_id=enrollment.user_id, course_run_id=target.id).first():
        raise HTTPException(status_code=400, detail="Already enrolled")
    username = enrollment.user.username
    user_id = enrollment.user_id
    db.delete(enrollment)
    db.flush()
    db.add(CourseRunEnrollment(user_id=user_id, course_run_id=target.id, sequence=len(target.enrollments) + 1))
    db.commit()
    redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{source.id}/enrollments/", status_code=302)
    add_flash(redirect, request, f"Moved {username} to {target.title}.", "success"); return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove")
async def course_run_unenroll(
    slug: str, course_run_id: int, enrollment_id: int, request: Request, csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor), current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token): raise HTTPException(status_code=403, detail="Invalid CSRF token")
    if not _can_manage_enrollments(ctx, current_user):
        redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302)
        add_flash(redirect, request, ENROLLMENT_PERMISSION_ERROR, "error")
        return redirect
    run = db.get(CourseRun, course_run_id); enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not run or not enrollment or enrollment.course_run_id != run.id: raise HTTPException(status_code=404)
    username = enrollment.user.username; db.delete(enrollment); db.commit()
    redirect = RedirectResponse(f"/courses/{slug}/instructor/courseruns/{run.id}/enrollments/", status_code=302)
    add_flash(redirect, request, f"Removed {username} from {run.title}.", "success"); return redirect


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
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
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

    participants = (
        db.query(CourseUser)
        .join(CourseUser.user)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .order_by(User.username)
        .all()
    )
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    next_tests = {
        participant.user_id: _next_unpassed_test(db, participant.user_id, ctx.course.id)
        for participant in participants
    }
    base.update({
        "test_date": test_date,
        "registrations": registrations,
        "participants": participants,
        "tests": ctx.course.tests,
        "next_tests": next_tests,
    })
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


def _next_unpassed_test(db: Session, user_id: int, course_id: int) -> Test | None:
    """Return the first course test without an attended, passing result."""
    tests = db.query(Test).filter(Test.course_id == course_id).order_by(Test.running_number).all()
    passed_ids = {
        reg.test_id
        for reg in db.query(TestRegistration)
        .join(Test)
        .filter(TestRegistration.user_id == user_id, Test.course_id == course_id)
        .all()
        if reg.result and reg.result.attended and reg.result.passed is True
    }
    return next((test for test in tests if test.id not in passed_ids), None)


def _results_redirect(slug: str, test_date_id: int) -> RedirectResponse:
    return RedirectResponse(
        f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=303
    )


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add")
async def add_test_result_registration(
    slug: str,
    test_date_id: int,
    request: Request,
    user_id: int = Form(...),
    test_id: str = Form(default=""),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)
    course_user = db.query(CourseUser).filter_by(
        user_id=user_id, course_id=ctx.course.id, is_participant=True
    ).first()
    if not course_user:
        raise HTTPException(status_code=404)
    chosen = db.get(Test, int(test_id)) if test_id.strip() else _next_unpassed_test(db, user_id, ctx.course.id)
    if not chosen or chosen.course_id != ctx.course.id:
        redirect = _results_redirect(slug, test_date_id)
        add_flash(redirect, request, "Choose a test for this participant.", "error")
        return redirect
    duplicate = db.query(TestRegistration).filter_by(
        user_id=user_id, test_id=chosen.id, test_date_id=test_date_id
    ).first()
    if duplicate:
        redirect = _results_redirect(slug, test_date_id)
        add_flash(redirect, request, f"{course_user.user.username} is already registered for {chosen.title} on this date.", "error")
        return redirect
    db.add(TestRegistration(user_id=user_id, test_id=chosen.id, test_date_id=test_date_id))
    db.commit()
    redirect = _results_redirect(slug, test_date_id)
    add_flash(redirect, request, f"{course_user.user.username} registered for {chosen.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/{registration_id}/change-test")
async def change_test_registration(
    slug: str,
    test_date_id: int,
    registration_id: int,
    request: Request,
    test_id: str = Form(default=""),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    reg = db.get(TestRegistration, registration_id)
    if not reg or reg.test_date_id != test_date_id or reg.test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)
    chosen = db.get(Test, int(test_id)) if test_id.strip() else _next_unpassed_test(db, reg.user_id, ctx.course.id)
    if not chosen or chosen.course_id != ctx.course.id:
        redirect = _results_redirect(slug, test_date_id)
        add_flash(redirect, request, "Choose a test.", "error")
        return redirect
    duplicate = db.query(TestRegistration).filter(
        TestRegistration.user_id == reg.user_id,
        TestRegistration.test_id == chosen.id,
        TestRegistration.test_date_id == test_date_id,
        TestRegistration.id != reg.id,
    ).first()
    if duplicate:
        redirect = _results_redirect(slug, test_date_id)
        add_flash(redirect, request, f"{reg.user.username} is already registered for {chosen.title} on this date.", "error")
        return redirect
    reg.test_id = chosen.id
    db.commit()
    redirect = _results_redirect(slug, test_date_id)
    add_flash(redirect, request, f"{reg.user.username}'s registration was moved to {chosen.title}.", "success")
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
