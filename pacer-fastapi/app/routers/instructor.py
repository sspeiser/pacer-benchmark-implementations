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
from app.services.progress import ProgressCalculator, TestStatus, UnitStatus

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


def _get_instructor_active_runs(db: Session, ctx: CourseContext, current_user: User) -> list[CourseRun]:
    """Get active runs assigned to the current user as instructor."""
    return (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.status == "active",
            CourseRun.instructor_id == current_user.id,
        )
        .order_by(CourseRun.start_date)
        .all()
    )


def _instructor_base_ctx(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
) -> dict:
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)
    active_runs = _get_instructor_active_runs(db, ctx, current_user)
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
    
    # Precompute enrolled count (excluding staff and demo-run enrollments) for each run
    from app.models import CourseUser as CU  # For join with is_participant check
    enrolled_counts: dict[int, int] = {}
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
        enrolled_counts[run.id] = count

    base.update(
        {
            "course_runs": course_runs,
            "status_filter": status if status in RUN_STATUSES else "all",
            "scope_filter": "my" if scope == "my" else "all",
            "enrolled_counts": enrolled_counts,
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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Get participants enrolled in this run
    # Exclude staff users and users whose ONLY enrollment is through demo runs
    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .join(CourseRunEnrollment.user)
        .filter(User.is_staff == False)  # noqa: E712
        .all()
    )
    enrolled_user_ids = [e.user_id for e in enrollments]
    
    # Filter out users who are ONLY in demo runs (no non-demo enrollment at all)
    # This means they're enrolled in this specific run but only because it's their only enrollment
    final_enrolled_ids = set()
    for uid in enrolled_user_ids:
        # Count non-demo enrollments for this user
        non_demo_count = (
            db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == uid,
                CourseRun.course_id == ctx.course.id,
                CourseRun.status != "demo",
            )
            .count()
        )
        if non_demo_count > 0:
            final_enrolled_ids.add(uid)
    enrolled_user_ids = list(final_enrolled_ids)

    # Get progress data for each enrolled participant
    calc = ProgressCalculator(db, ctx.course)
    participants_info = []
    for uid in enrolled_user_ids:
        overview = calc.get_participant_overview()
        for p in overview:
            if p.user_id == uid:
                participants_info.append(p)
                break

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["Name", "Email", "Units", "Tests", "Failed", "Next Unit", "Next Test", "Status"]
        )
        for p in participants_info:
            # Find next unit and next test
            unit_infos = calc.get_unit_progress_for_user(p.user_id)
            test_infos = calc.get_test_progress_for_user(p.user_id)
            
            failed_count = sum(
                1 for ti in test_infos if ti.status.value == "failed"
            )
            
            next_unit = None
            for ui in unit_infos:
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                    next_unit = ui.unit.title
                    break
            
            next_test = None
            for ti in test_infos:
                if ti.status not in (
                    TestStatus.PASSED_ON_TIME,
                    TestStatus.PASSED_LATE,
                    TestStatus.FAILED,
                    TestStatus.REGISTERED_NOT_GRADED,
                    TestStatus.PENDING_GRADE,
                ):
                    next_test = ti.test.title
                    break
            
            writer.writerow(
                [
                    p.full_name,
                    p.email,
                    f"{p.completed_units} / {p.total_units}",
                    f"{p.passed_tests} / {p.total_tests}",
                    failed_count,
                    next_unit or "—",
                    next_test or "—",
                    _status_label(p.status.value),
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=run-{course_run_id}-overview.csv"},
        )

    # Build detailed participant info with next unit, next test, and failed count
    detailed_participants = []
    for p in participants_info:
        unit_infos = calc.get_unit_progress_for_user(p.user_id)
        test_infos = calc.get_test_progress_for_user(p.user_id)

        failed_count = sum(
            1 for ti in test_infos if ti.status.value == "failed"
        )

        next_unit = None
        for ui in unit_infos:
            if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                next_unit = ui.unit.title
                break

        next_test = None
        for ti in test_infos:
            if ti.status not in (
                TestStatus.PASSED_ON_TIME,
                TestStatus.PASSED_LATE,
                TestStatus.FAILED,
                TestStatus.REGISTERED_NOT_GRADED,
                TestStatus.PENDING_GRADE,
            ):
                next_test = ti.test.title
                break

        detailed_participants.append({
            **p.__dict__,
            "failed_tests": failed_count,
            "next_unit": next_unit,
            "next_test": next_test,
        })

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": detailed_participants,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


def _status_label(status_value: str) -> str:
    """Convert status value to display label."""
    if status_value == "green":
        return "On track"
    elif status_value == "yellow":
        return "Slightly behind"
    elif status_value == "red":
        return "Behind"
    return status_value


# ---- Course run enrollments ----

def _get_candidate_runs_for_user(
    db: Session,
    course_id: int,
    user_id: int,
    exclude_run_id: int,
) -> list[CourseRun]:
    """Get runs a user is NOT enrolled in, excluding the run they're being moved from."""
    # Get all run IDs this user is already enrolled in (for this course)
    enrolled_run_ids = (
        db.query(CourseRunEnrollment.course_run_id)
        .filter(
            CourseRunEnrollment.user_id == user_id,
        )
        .join(CourseRunEnrollment.course_run)
        .filter(CourseRun.course_id == course_id)
        .all()
    )
    enrolled_run_ids = {r[0] for r in enrolled_run_ids}
    
    # Get all runs for the course that user is NOT enrolled in
    candidate_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == course_id,
            ~CourseRun.id.in_([*enrolled_run_ids, exclude_run_id]),
        )
        .order_by(CourseRun.start_date)
        .all()
    )
    return candidate_runs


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
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Require course access for viewing enrollments page
    if not ctx.has_course_access:
        raise HTTPException(status_code=403, detail="Course access required")

    # Get enrolled participants for this run
    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    # Get all course participants
    all_course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )

    enrolled = [cu for cu in all_course_users if cu.user_id in enrolled_user_ids]
    not_enrolled = [cu for cu in all_course_users if cu.user_id not in enrolled_user_ids]
    
    # Build a map of user_id -> candidate target runs (only for instructors who can manage)
    candidates_map: dict[int, list[CourseRun]] = {}
    if ctx.can_manage_enrollments:
        for cu in enrolled:
            candidates_map[cu.user_id] = _get_candidate_runs_for_user(
                db, ctx.course.id, cu.user_id, course_run_id
            )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrolled": enrolled,
            "not_enrolled": not_enrolled,
            "candidates_map": candidates_map,
            "can_manage_enrollments": ctx.can_manage_enrollments,
        }
    )
    
    # Add helper to template context
    def candidate_runs_for(user_id: int) -> list[CourseRun]:
        return candidates_map.get(user_id, [])
    
    base["candidate_runs_for"] = candidate_runs_for
    
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def course_run_enrollments_post(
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

    # Only instructors or staff can change enrollments
    if not ctx.can_manage_enrollments:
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
        raise HTTPException(status_code=404, detail="Course user not found")

    # Check if already enrolled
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
        add_flash(redirect, request, "Participant is already enrolled in this run.", "error")
        return redirect

    # Get current max sequence for this run
    max_seq_result = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .order_by(CourseRunEnrollment.sequence.desc())
        .first()
    )
    next_seq = (max_seq_result.sequence + 1) if max_seq_result else 1

    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
        sequence=next_seq,
    )
    db.add(enrollment)
    db.commit()

    username = course_user.user.username if course_user.user else ""
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Enrolled {username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{course_user_id}/remove")
async def course_run_enrollment_remove(
    slug: str,
    course_run_id: int,
    course_user_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Only instructors or staff can change enrollments
    if not ctx.can_manage_enrollments:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Get the actual CourseUser to find username
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.id == course_user_id,
            CourseUser.course_id == ctx.course.id,
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404, detail="Course user not found")

    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == course_run_id,
            CourseRunEnrollment.user_id == course_user.user_id,
        )
        .first()
    )
    if not enrollment:
        raise HTTPException(status_code=404, detail="Enrollment not found")

    db.delete(enrollment)
    db.commit()

    username = course_user.user.username if course_user.user else ""
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{course_user_id}/move")
async def course_run_enrollment_move(
    slug: str,
    course_run_id: int,
    course_user_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Only instructors or staff can change enrollments
    if not ctx.can_manage_enrollments:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    source_run = db.get(CourseRun, course_run_id)
    if not source_run or source_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Cannot move to the same run
    if course_run_id == target_run_id:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Cannot move to the same run.", "error")
        return redirect

    # Get the actual CourseUser to find username
    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.id == course_user_id,
            CourseUser.course_id == ctx.course.id,
        )
        .first()
    )
    if not course_user:
        raise HTTPException(status_code=404, detail="Course user not found")

    # Find the enrollment in source run
    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == course_run_id,
            CourseRunEnrollment.user_id == course_user.user_id,
        )
        .first()
    )
    if not enrollment:
        raise HTTPException(status_code=404, detail="Enrollment not found")

    # Check user is not already enrolled in target run
    existing_target = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == target_run_id,
            CourseRunEnrollment.user_id == course_user.user_id,
        )
        .first()
    )
    if existing_target:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Participant is already enrolled in that run.", "error")
        return redirect

    # Remove from source run
    db.delete(enrollment)
    
    # Add to target run with next sequence number
    max_seq_result = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == target_run_id)
        .order_by(CourseRunEnrollment.sequence.desc())
        .first()
    )
    next_seq = (max_seq_result.sequence + 1) if max_seq_result else 1

    new_enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=target_run_id,
        sequence=next_seq,
    )
    db.add(new_enrollment)
    db.commit()

    username = course_user.user.username if course_user.user else ""
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Moved {username} to {target_run.title}.", "success")
    return redirect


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


# ---- Helper: find next not-yet-passed test ----

def _next_not_yet_passed_test(db: Session, course_id: int, user_id: int) -> Test | None:
    """
    Return the lowest-numbered test in the course for which the participant has
    no recorded passing result. A passing result is one where the participant
    attended and was graded as having passed.
    """
    tests = (
        db.query(Test)
        .filter(Test.course_id == course_id)
        .order_by(Test.running_number)
        .all()
    )

    for test in tests:
        # Check if participant has ANY passing result for this test across all registrations
        has_passing_result = (
            db.query(TestRegistration)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .count()
            > 0
        )
        if not has_passing_result:
            return test

    return None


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

    # Get all course participants (for walk-in select)
    course_participants = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .join(CourseUser.user)
        .all()
    )

    # Get all course tests (for test selection)
    course_tests = (
        db.query(Test)
        .filter(Test.course_id == ctx.course.id)
        .order_by(Test.running_number)
        .all()
    )

    # Pre-compute next-not-yet-passed test for each registered participant
    # and for all participants (for walk-in defaults)
    reg_next_test: dict[int, int | None] = {}
    for reg in registrations:
        next_test = _next_not_yet_passed_test(db, ctx.course.id, reg.user_id)
        reg_next_test[reg.id] = next_test.id if next_test else None

    # Build a map of user_id -> next not-yet-passed test (for all participants)
    participant_next_test: dict[int, int | None] = {}
    for cu in course_participants:
        next_test = _next_not_yet_passed_test(db, ctx.course.id, cu.user_id)
        participant_next_test[cu.user_id] = next_test.id if next_test else None

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "course_participants": course_participants,
            "course_tests": course_tests,
            "reg_next_test": reg_next_test,
            "participant_next_test": participant_next_test,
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


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add-participant")
async def test_results_add_participant(
    slug: str,
    test_date_id: int,
    request: Request,
    user_id: int = Form(...),
    test_id: int = Form(default=0),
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
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, "Participant not found in this course.", "error")
        return redirect

    # Determine the test: explicit choice or next not-yet-passed
    target_test_id = None
    if test_id > 0:
        # Verify the chosen test belongs to this course
        chosen_test = db.get(Test, test_id)
        if chosen_test and chosen_test.course_id == ctx.course.id:
            target_test_id = test_id
    
    if target_test_id is None:
        # Use next not-yet-passed test
        next_test = _next_not_yet_passed_test(db, ctx.course.id, user_id)
        if next_test:
            target_test_id = next_test.id

    if target_test_id is None:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, "No valid test selected and no default available.", "error")
        return redirect

    # Check for duplicate registration (same user, same test, same date)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id == target_test_id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        target_test = db.get(Test, target_test_id)
        username = course_user.user.username if course_user.user else ""
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(
            redirect,
            request,
            f"{username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    # Create the registration (no result)
    registration = TestRegistration(
        user_id=user_id,
        test_id=target_test_id,
        test_date_id=test_date_id,
    )
    db.add(registration)
    db.commit()

    target_test = db.get(Test, target_test_id)
    username = course_user.user.username if course_user.user else ""
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    add_flash(
        redirect,
        request,
        f"Registered {username} for {target_test.title}.",
        "success",
    )
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/change-test")
async def test_results_change_test(
    slug: str,
    test_date_id: int,
    request: Request,
    registration_id: int = Form(...),
    new_test_id: int = Form(...),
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

    registration = db.get(TestRegistration, registration_id)
    if not registration or registration.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    # If using default (test_id=0 means next not-yet-passed)
    target_test_id = None
    if new_test_id > 0:
        # Verify the chosen test belongs to this course
        chosen_test = db.get(Test, new_test_id)
        if chosen_test and chosen_test.course_id == ctx.course.id:
            target_test_id = new_test_id
    
    if target_test_id is None:
        # Use next not-yet-passed test
        next_test = _next_not_yet_passed_test(db, ctx.course.id, registration.user_id)
        if next_test:
            target_test_id = next_test.id

    if target_test_id is None:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, "No valid test selected and no default available.", "error")
        return redirect

    # Check for duplicate (changing to a different test shouldn't create duplicate,
    # but changing to the same test would still be a valid no-op if we handle it)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == registration.user_id,
            TestRegistration.test_id == target_test_id,
            TestRegistration.test_date_id == test_date_id,
            TestRegistration.id != registration.id,  # exclude self
        )
        .first()
    )
    if existing:
        target_test = db.get(Test, target_test_id)
        username = registration.user.username if registration.user else ""
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(
            redirect,
            request,
            f"{username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    # Change the test (keeps all existing result data intact)
    old_test = registration.test
    registration.test_id = target_test_id
    db.commit()

    new_test = db.get(Test, target_test_id)
    username = registration.user.username if registration.user else ""
    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    if old_test and new_test:
        add_flash(
            redirect,
            request,
            f"Moved {username} from {old_test.title} to {new_test.title}.",
            "success",
        )
    else:
        add_flash(
            redirect,
            request,
            f"Updated registration for {username}.",
            "success",
        )
    return redirect


@router.get("/{slug}/instructor/json/next-not-yet-passed-test/{user_id}")
def get_next_not_yet_passed_test_json(
    slug: str,
    user_id: int,
    request: Request,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return next not-yet-passed test info for a participant (for JS defaults)."""
    test = _next_not_yet_passed_test(db, ctx.course.id, user_id)
    if test:
        return {"test_id": test.id, "title": test.title}
    return {"test_id": None, "title": None}
