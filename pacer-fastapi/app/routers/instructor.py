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
from app.deps import CourseContext, INSTRUCTOR_ONLY_MSG, get_course_context, get_current_user, require_instructor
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


def _next_not_yet_passed_test(
    db: Session,
    course_id: int,
    user_id: int,
) -> Test | None:
    """Find the lowest-numbered test for which the participant has no passing result.

    A passing result = attended AND passed=True.
    Returns the Test if found, or None if all tests are passed (or no tests exist).
    """
    tests = (
        db.query(Test)
        .filter(Test.course_id == course_id)
        .order_by(Test.running_number)
        .all()
    )

    for test in tests:
        # Check if participant has a passing result for this test
        reg = (
            db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test.id,
            )
            .first()
        )
        if reg is None:
            # Not registered at all — hasn't passed it
            return test
        result = reg.result
        if result is None:
            # No result recorded — hasn't passed it
            return test
        if not result.attended:
            # Was absent — doesn't count as passed
            return test
        if result.passed != True:
            # Attended but failed or pass/fail unset — hasn't passed it
            return test
    # All tests are passed (or no tests)
    return None


def _get_course_participants(db: Session, course_id: int) -> list[User]:
    """Get all course participants (non-staff)."""
    return (
        db.query(User)
        .join(CourseUser, CourseUser.user_id == User.id)
        .filter(
            CourseUser.course_id == course_id,
            CourseUser.is_participant == True,  # noqa: E712
            User.is_staff == False,  # noqa: E712
        )
        .order_by(User.username)
        .all()
    )
from app.services.activity import log_activity
from app.services.progress import ProgressCalculator, UnitStatus, TestStatus, ParticipantStatus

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

    # Active runs where this instructor is the assigned instructor
    active_assigned_runs = (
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
        "active_assigned_runs": active_assigned_runs,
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

    base.update(
        {
            "course_runs": course_runs,
            "status_filter": status if status in RUN_STATUSES else "all",
            "scope_filter": "my" if scope == "my" else "all",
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

    # Gather data for add-participant and change-test controls
    tests = ctx.course.tests  # All course tests, ordered by running_number
    participants = _get_course_participants(db, ctx.course.id)

    # For each registration, compute the participant's next not-yet-passed test
    reg_next_not_yet_passed: dict[int, Test | None] = {}
    for reg in registrations:
        reg_next_not_yet_passed[reg.id] = _next_not_yet_passed_test(db, ctx.course.id, reg.user_id)

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update({
        "test_date": test_date,
        "registrations": registrations,
        "tests": tests,
        "participants": participants,
        "reg_next_not_yet_passed": reg_next_not_yet_passed,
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

        # Only update pass/fail if explicitly chosen (not empty/unset)
        if reg.result:
            reg.result.attended = attended
            reg.result.percentage = percentage
            reg.result.notes = notes
            reg.result.recorded_at = datetime.utcnow()
            reg.result.recorded_by_id = current_user.id
            # Only update passed if a value was explicitly selected
            if passed_str == "true":
                reg.result.passed = True
            elif passed_str == "false":
                reg.result.passed = False
            # else: leave passed unchanged (unset)
        else:
            result = TestResult(
                test_registration_id=reg.id,
                attended=attended,
                percentage=percentage,
                passed=None,  # Never set pass/fail on creation from a blank form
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


# ---- Add walk-in participant ----

@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add-participant/")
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

    user = db.get(User, user_id)
    if not user:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, "Participant not found.", "error")
        return redirect

    # If no test chosen explicitly, use the participant's next not-yet-passed test
    if not test_id:
        next_test = _next_not_yet_passed_test(db, ctx.course.id, user_id)
        if next_test is None:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
            )
            add_flash(redirect, request, "Participant has no next not-yet-passed test. Please choose a test explicitly.", "error")
            return redirect
        test_id = next_test.id

    target_test = db.get(Test, test_id)
    if not target_test or target_test.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Check for duplicate registration (same user, same test, same date)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id == test_id,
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
            f"{user.username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    # Create the registration — no result attached initially
    reg = TestRegistration(
        user_id=user_id,
        test_id=test_id,
        test_date_id=test_date_id,
    )
    db.add(reg)
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "TEST_REGISTRATION_ADD", "test_registration", reg.id)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, f"{user.username} registered for {target_test.title}.", "success")
    return redirect


# ---- Change registration's test ----

@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/change-test/")
async def test_results_change_test(
    slug: str,
    test_date_id: int,
    request: Request,
    registration_id: int = Form(...),
    new_test_id: int = Form(default=0),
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

    reg = db.get(TestRegistration, registration_id)
    if not reg or reg.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    # If no test chosen explicitly (defaults to 0), use the participant's next not-yet-passed test
    if not new_test_id:
        next_test = _next_not_yet_passed_test(db, ctx.course.id, reg.user_id)
        if next_test is None:
            redirect = RedirectResponse(
                url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
            )
            add_flash(redirect, request, "Participant has no next not-yet-passed test. Please choose a test explicitly.", "error")
            return redirect
        new_test_id = next_test.id

    target_test = db.get(Test, new_test_id)
    if not target_test or target_test.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Check for duplicate (same user, same test, same date — but different registration)
    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == reg.user_id,
            TestRegistration.test_id == new_test_id,
            TestRegistration.test_date_id == test_date_id,
            TestRegistration.id != reg.id,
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
            f"{reg.user.username} is already registered for {target_test.title} on this date.",
            "error",
        )
        return redirect

    old_test_title = reg.test.title if reg.test else "(Unknown test)"
    # Change only the test — leave result (score, pass/fail, attended, notes) intact
    reg.test_id = new_test_id
    db.commit()

    log_activity(db, current_user.id, ctx.course.id, "TEST_REGISTRATION_CHANGE_TEST", "test_registration", reg.id)

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, f"Registration moved from {old_test_title} to {target_test.title}.", "success")
    return redirect


# ---- Course run overview ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/")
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
    participants = calc.get_run_participant_overview(course_run_id)

    # Compute next-test summary for this run
    next_test_summary = calc._compute_next_test_summary(course_run_id)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["Name", "Course runs", "Email", "Completed Units", "Total Units",
             "Passed Tests", "Total Tests", "Test failures", "Open failures",
             "Days since last attended", "Registered ahead", "Status"]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.course_runs_count,
                    p.email,
                    p.completed_units,
                    p.total_units,
                    p.passed_tests,
                    p.total_tests,
                    p.failed_tests,
                    p.open_failures if p.open_failures is not None else "",
                    p.days_since_last_attended if p.days_since_last_attended is not None else "",
                    "\u2713" if p.has_future_registration else "",
                    p.display_name,
                ]
            )
        output.seek(0)
        filename = f"{course_run.title}-overview.csv".replace(" ", "-")
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename}.csv"},
        )

    base_ctx = _instructor_base_ctx(request, response, ctx, current_user, db)
    base_ctx.update({
        "course_run": course_run,
        "participants": participants,
        "next_test_summary": next_test_summary,
    })
    return _templates().TemplateResponse(request, "courses/run_overview.html", base_ctx)


# ---- Course run enrollments ----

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
    # Only course participants or instructors can view;
    # only instructors (or staff) can manage enrollments.
    if not ctx.has_course_access and not ctx.is_staff:
        raise HTTPException(status_code=403, detail="Access denied")

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Flag to control whether mutating controls are shown
    can_manage_enrollments = ctx.is_course_manager
    base["can_manage_enrollments"] = can_manage_enrollments

    if not can_manage_enrollments:
        # Non-instructors see the message but no controls
        base["instructor_only_message"] = INSTRUCTOR_ONLY_MSG

    # Always get enrolled participants for everyone to view the roster
    enrolled_enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrolled_enrollments}

    # Get the CourseUser records for these users
    enrolled_course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.user_id.in_(enrolled_user_ids),
        )
        .all()
    ) if enrolled_enrollments else []

    # Build list with course_user_id for removal (only needed by instructors)
    enrolled_list = []
    user_id_to_cu = {cu.user_id: cu for cu in enrolled_course_users}
    for enrollment in enrolled_enrollments:
        cu = user_id_to_cu.get(enrollment.user_id)
        if cu:
            entry = {
                "id": enrollment.id,
                "user_id": enrollment.user_id,
                "course_run_id": enrollment.course_run_id,
                "sequence": getattr(enrollment, 'sequence', None),
                "course_user_id": cu.id,
                "user": cu.user,  # Include the user object for template display
            }
            if can_manage_enrollments:
                # Get all runs this user is enrolled in (for move filtering)
                user_enrolled_runs = (
                    db.query(CourseRunEnrollment)
                    .filter(CourseRunEnrollment.user_id == enrollment.user_id)
                    .all()
                )
                entry["enrolled_run_ids"] = {e.course_run_id for e in user_enrolled_runs}
            enrolled_list.append(entry)

    # Available participants and candidate runs only for managers
    available_participants = []
    candidate_runs = []
    if can_manage_enrollments:
        if enrolled_user_ids:
            available_participants = (
                db.query(CourseUser)
                .filter(
                    CourseUser.course_id == ctx.course.id,
                    CourseUser.is_participant == True,  # noqa: E712
                    ~CourseUser.user_id.in_(enrolled_user_ids),
                )
                .all()
            )
        else:
            # All participants are available if no one is enrolled yet
            available_participants = (
                db.query(CourseUser)
                .filter(
                    CourseUser.course_id == ctx.course.id,
                    CourseUser.is_participant == True,  # noqa: E712
                )
                .all()
            )

        # Get candidate runs for moving (exclude source run and Demo runs)
        candidate_runs = (
            db.query(CourseRun)
            .filter(
                CourseRun.course_id == ctx.course.id,
                CourseRun.id != course_run_id,
                CourseRun.status != "demo",
            )
            .order_by(CourseRun.semester.desc())
            .all()
        )

    base.update({
        "course_run": course_run,
        "enrolled_participants": enrolled_list,
        "available_participants": available_participants,
        "candidate_runs": candidate_runs,
    })
    return _templates().TemplateResponse(request, "courses/run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def course_run_enroll_participant(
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

    if not ctx.is_course_manager:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, INSTRUCTOR_ONLY_MSG, "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Don't enroll twice
    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Already enrolled in this run.", "error")
        return redirect

    enrollment = CourseRunEnrollment(
        user_id=course_user.user_id,
        course_run_id=course_run_id,
    )
    db.add(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Enrolled {course_user.user.username} in {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{course_user_id}/remove/")
async def course_run_remove_participant(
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

    if not ctx.is_course_manager:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, INSTRUCTOR_ONLY_MSG, "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Remove enrollment from this run
    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == course_run_id,
        )
        .first()
    )
    if not enrollment:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Not enrolled in this run.", "error")
        return redirect

    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
    )
    add_flash(redirect, request, f"Removed {course_user.user.username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{course_user_id}/move/")
async def course_run_move_participant(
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

    if not ctx.is_course_manager:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, INSTRUCTOR_ONLY_MSG, "error")
        return redirect

    source_run = db.get(CourseRun, course_run_id)
    if not source_run or source_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Get existing enrollment in this (source) run and remove it
    enrollment = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == source_run.id,
        )
        .first()
    )
    if not enrollment:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/", status_code=302
        )
        add_flash(redirect, request, "Not enrolled in this run.", "error")
        return redirect

    db.delete(enrollment)
    db.flush()

    # Check if already enrolled in target run
    existing_target = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == course_user.user_id,
            CourseRunEnrollment.course_run_id == target_run.id,
        )
        .first()
    )
    if not existing_target:
        new_enrollment = CourseRunEnrollment(
            user_id=course_user.user_id,
            course_run_id=target_run.id,
        )
        db.add(new_enrollment)

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{source_run.id}/enrollments/", status_code=302
    )
    add_flash(
        redirect,
        request,
        f"Moved {course_user.user.username} to {target_run.title}.",
        "success",
    )
    return redirect


# ---- Student detail page (read-only) ----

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
    """Read-only detail page for a student across their whole course history."""
    # Get the participant and verify they belong to this course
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
        raise HTTPException(status_code=404, detail="Participant not found")

    participant = course_user.user

    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    # ---- Gather stats using ProgressCalculator (same source as run overview) ----
    calc = ProgressCalculator(db, ctx.course)

    # Get a dummy run just to compute stats; we use the participant's own enrollments
    # to get course-run counts etc. But for stats like units/tests progress we need
    # the full calculation which uses pace and runs.
    
    unit_infos = calc.get_unit_progress_for_user(user_id)
    test_infos = calc.get_test_progress_for_user(user_id)

    completed_units = sum(
        1 for ui in unit_infos if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
    )
    passed_tests = sum(
        1 for ti in test_infos if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
    )
    
    # Total test failures
    total_test_failures = calc._count_total_test_failures(user_id)

    # Next test
    next_test_obj = calc._get_next_not_yet_passed_test(user_id)
    next_test_label = f"Test {next_test_obj.running_number}: {next_test_obj.title}" if next_test_obj else "None"

    # Open failures
    open_failures = None
    if next_test_obj:
        open_failures = calc._count_open_failures(user_id, next_test_obj.id)

    # Days since last attended
    days_since_last = calc._days_since_last_attended(user_id)

    # Has future registration (registered ahead)
    has_future = calc._has_future_registration(user_id)

    # Course runs count
    course_runs_count = calc._count_non_demo_runs(user_id)

    # Compute status (same logic as run overview)
    overdue_units = sum(
        1 for ui in unit_infos if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
    )
    overdue_tests = sum(
        1 for ti in test_infos if ti.status == TestStatus.OVERDUE
    )
    if overdue_units >= 4 or overdue_tests >= 2:
        status = ParticipantStatus.RED
    elif overdue_units >= 2 or overdue_tests >= 1:
        status = ParticipantStatus.YELLOW
    else:
        status = ParticipantStatus.GREEN

    status_label = {
        ParticipantStatus.GREEN: "On track",
        ParticipantStatus.YELLOW: "Behind",
        ParticipantStatus.RED: "At risk",
    }[status]

    # ---- Course runs the student is enrolled in ----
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

    course_runs_list = []
    for enrollment in enrollments:
        run = enrollment.course_run
        course_runs_list.append({
            "id": run.id,
            "title": run.title,
            "start_date": run.start_date,
            "end_date": run.end_date,
            "status": run.status,
            "sequence": enrollment.sequence,
        })

    # ---- Unit progress ----
    finished_units = []
    in_progress_units = []
    for ui in unit_infos:
        if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
            finished_units.append({
                "number": ui.unit.running_number,
                "title": ui.unit.title,
                "finished_at": ui.progress.finished_at if ui.progress else None,
            })
        elif ui.status in (UnitStatus.IN_PROGRESS, UnitStatus.BEHIND):
            in_progress_units.append({
                "number": ui.unit.running_number,
                "title": ui.unit.title,
            })

    # ---- Test history (all registrations) ----
    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.user_id == user_id)
        .join(TestRegistration.test)
        .filter(Test.course_id == ctx.course.id)
        .order_by(TestRegistration.registered_at)
        .all()
    )

    test_history = []
    for reg in registrations:
        result = reg.result
        if result is None:
            # Awaiting a result
            test_history.append({
                "test_number": reg.test.running_number,
                "test_title": reg.test.title,
                "test_date": reg.test_date.scheduled_at,
                "has_result": False,
                "attended": None,
                "percentage": None,
                "passed": None,
                "notes": "",
            })
        else:
            test_history.append({
                "test_number": reg.test.running_number,
                "test_title": reg.test.title,
                "test_date": reg.test_date.scheduled_at,
                "has_result": True,
                "attended": result.attended,
                "percentage": result.percentage,
                "passed": result.passed,
                "notes": result.notes or "",
            })

    base.update({
        "student": participant,
        "course_user": course_user,
        # Statistics
        "stats_course_runs": course_runs_count,
        "stats_units": f"{completed_units} / {len(unit_infos)}",
        "stats_tests": f"{passed_tests} / {len(test_infos)}",
        "stats_test_failures": total_test_failures,
        "stats_open_failures": open_failures if open_failures is not None else None,
        "stats_days_since_last_attended": days_since_last if days_since_last is not None else None,
        "stats_registered_ahead": has_future,
        "stats_next_test": next_test_label,
        "stats_pace": course_user.pace,
        "stats_status": status_label,
        # Course runs
        "course_runs_list": course_runs_list,
        # Unit progress
        "finished_units": finished_units,
        "in_progress_units": in_progress_units,
        # Test history
        "test_history": test_history,
    })

    return _templates().TemplateResponse(request, "courses/student_detail.html", base)
