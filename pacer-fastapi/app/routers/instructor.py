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
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import (
    CourseContext,
    can_manage_course,
    get_course_context,
    get_current_user,
    require_course_manager,
    require_instructor,
    require_run_view,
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


# ---- Course runs ----

STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
RUN_STATUSES = ["active", "completed", "demo"]
STATUS_LABELS = {"active": "Active", "completed": "Completed", "demo": "Demo"}
SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


def _instructor_candidates(db: Session, course: Course, current_instructor_id: int | None = None) -> list[User]:
    """Every staff user together with every instructor of the course.

    The currently assigned instructor, if any, is always included so it stays
    selectable on the edit form even if it is neither staff nor a course
    instructor.
    """
    staff = db.query(User).filter(User.is_staff == True).all()  # noqa: E712
    course_instructors = (
        db.query(User)
        .join(CourseUser, CourseUser.user_id == User.id)
        .filter(CourseUser.course_id == course.id, CourseUser.is_instructor == True)  # noqa: E712
        .all()
    )
    by_id: dict[int, User] = {}
    for u in [*staff, *course_instructors]:
        by_id[u.id] = u
    if current_instructor_id is not None and current_instructor_id not in by_id:
        assigned = db.get(User, current_instructor_id)
        if assigned is not None:
            by_id[assigned.id] = assigned
    return sorted(by_id.values(), key=lambda u: (u.username or u.email).lower())


def _run_form_ctx(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    course_run: CourseRun | None,
) -> dict:
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    instructor_id = course_run.instructor_id if course_run else None
    base.update(
        {
            "course_run": course_run,
            "instructors": _instructor_candidates(db, ctx.course, instructor_id),
            "study_programs": STUDY_PROGRAMS,
            "course_levels": COURSE_LEVELS,
            "statuses": RUN_STATUSES,
            "status_labels": STATUS_LABELS,
        }
    )
    return base


def _apply_run_form(
    course_run: CourseRun,
    *,
    title: str,
    semester: str,
    study_program: str,
    course_level: str,
    instructor: str,
    status: str,
    start_date: str,
    end_date: str,
    weeks: int,
    excluded_weeks: str,
    test_date_count: int,
) -> str | None:
    """Validate and copy submitted values onto ``course_run``.

    Returns an error message if validation fails (and leaves the run unchanged),
    otherwise ``None``.
    """
    status = status if status in RUN_STATUSES else "active"
    semester = semester.strip()

    # Semester format is enforced for every status except Demo (Requirement 7).
    # An unset (empty) semester is always allowed — it simply stays "to be
    # filled in"; only a non-empty, wrongly-formatted value is rejected.
    if status != "demo" and semester and not SEMESTER_RE.match(semester):
        return "Semester must look like 2026-WS or 2026-SS."

    try:
        parsed_start = datetime.strptime(start_date, "%Y-%m-%d").date()
        parsed_end = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        return "Start and end dates are required."

    try:
        excluded = sorted({int(w) for w in re.split(r"[\s,]+", excluded_weeks.strip()) if w})
    except ValueError:
        return "Excluded weeks must be a list of week numbers."

    program = study_program if study_program in STUDY_PROGRAMS else None
    level = course_level if course_level in COURSE_LEVELS else None
    instructor_id: int | None = int(instructor) if instructor.strip().isdigit() else None

    course_run.title = title.strip()
    course_run.semester = semester or None
    course_run.study_program = program
    course_run.course_level = level
    course_run.instructor_id = instructor_id
    course_run.status = status
    course_run.start_date = parsed_start
    course_run.end_date = parsed_end
    course_run.weeks = weeks
    course_run.excluded_weeks = json.dumps(excluded)
    course_run.test_date_count = test_date_count
    return None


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
    runs = query.all()

    # Sort: semester descending (unset last), then study program ascending,
    # then course level ascending. Stable sorts applied least-significant first.
    runs.sort(key=lambda r: (r.course_level or ""))
    runs.sort(key=lambda r: (r.study_program or ""))
    runs.sort(key=lambda r: (r.semester or ""), reverse=True)

    # Enrolled count excludes staff-role users and every enrollment made in a
    # Demo run (Requirement 6).
    enrolled_counts: dict[int, int] = {}
    for run in runs:
        if run.status == "demo":
            enrolled_counts[run.id] = 0
        else:
            enrolled_counts[run.id] = sum(1 for e in run.enrollments if not e.user.is_staff)

    base.update(
        {
            "course_runs": runs,
            "enrolled_counts": enrolled_counts,
            "status_filter": status,
            "scope": scope,
            "statuses": RUN_STATUSES,
            "status_labels": STATUS_LABELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def create_course_run_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _run_form_ctx(request, response, ctx, current_user, db, None)
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def create_course_run_post(
    slug: str,
    request: Request,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(default=""),
    end_date: str = Form(default=""),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = CourseRun(course_id=ctx.course.id)
    error = _apply_run_form(
        course_run,
        title=title,
        semester=semester,
        study_program=study_program,
        course_level=course_level,
        instructor=instructor,
        status=status,
        start_date=start_date,
        end_date=end_date,
        weeks=weeks,
        excluded_weeks=excluded_weeks,
        test_date_count=test_date_count,
    )
    if error:
        redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/new/", status_code=302)
        add_flash(redirect, request, error, "error")
        return redirect

    db.add(course_run)
    db.commit()

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=302)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def edit_course_run_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_course_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    base = _run_form_ctx(request, response, ctx, current_user, db, course_run)
    try:
        base["excluded_weeks_str"] = ", ".join(str(w) for w in json.loads(course_run.excluded_weeks))
    except (json.JSONDecodeError, TypeError):
        base["excluded_weeks_str"] = ""
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def edit_course_run_post(
    slug: str,
    course_run_id: int,
    request: Request,
    title: str = Form(default=""),
    semester: str = Form(default=""),
    study_program: str = Form(default=""),
    course_level: str = Form(default=""),
    instructor: str = Form(default=""),
    status: str = Form(default="active"),
    start_date: str = Form(default=""),
    end_date: str = Form(default=""),
    weeks: int = Form(default=12),
    excluded_weeks: str = Form(default=""),
    test_date_count: int = Form(default=6),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_course_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    error = _apply_run_form(
        course_run,
        title=title,
        semester=semester,
        study_program=study_program,
        course_level=course_level,
        instructor=instructor,
        status=status,
        start_date=start_date,
        end_date=end_date,
        weeks=weeks,
        excluded_weeks=excluded_weeks,
        test_date_count=test_date_count,
    )
    if error:
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/edit/", status_code=302
        )
        add_flash(redirect, request, error, "error")
        return redirect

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


# ---- Course-run overview ----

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

    participants = ProgressCalculator(db, ctx.course).get_run_participant_overview(course_run)

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Name",
                "Email",
                "Completed Units",
                "Total Units",
                "Passed Tests",
                "Total Tests",
                "Failed Tests",
                "Next Unit",
                "Next Test",
                "Status",
            ]
        )
        for p in participants:
            writer.writerow(
                [
                    p.full_name,
                    p.email,
                    p.completed_units,
                    p.total_units,
                    p.passed_tests,
                    p.total_tests,
                    p.failed_tests,
                    p.next_unit or "",
                    p.next_test or "",
                    p.status.label,
                ]
            )
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode()),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename={slug}-run-{course_run_id}-overview.csv"
            },
        )

    # Next-test summary over this run's participants: for each test of the course,
    # how many participants have it up next and how many of those have failed it.
    next_test_summary = []
    for test in ctx.course.tests:
        up_next = [p for p in participants if p.next_test_number == test.running_number]
        second_plus = sum(1 for p in up_next if (p.open_failures or 0) >= 1)
        next_test_summary.append(
            {"test": test, "up_next": len(up_next), "second_plus": second_plus}
        )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "participants": participants,
            "status_labels": STATUS_LABELS,
            "next_test_summary": next_test_summary,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Student detail (read-only) ----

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

    student = course_user.user
    calc = ProgressCalculator(db, ctx.course)
    stats = calc.get_participant_info(student, course_user.pace)

    # The course runs the student is enrolled in, over their whole history in the
    # course, each with the student's sequence within it.
    enrollments = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRun.course_id == ctx.course.id,
        )
        .order_by(CourseRunEnrollment.sequence, CourseRun.start_date)
        .all()
    )

    # Unit progress: the units the student has finished (with a finish date) and
    # the ones they have started but not yet finished.
    unit_progress = (
        db.query(UnitProgress)
        .join(UnitProgress.unit)
        .filter(
            UnitProgress.user_id == user_id,
            Unit.course_id == ctx.course.id,
        )
        .order_by(Unit.running_number)
        .all()
    )
    finished_units = [up for up in unit_progress if up.finished_at is not None]
    in_progress_units = [
        up
        for up in unit_progress
        if up.finished_at is None and up.started_at is not None
    ]

    # Test history: one entry per registration, with its recorded result if any.
    registrations = (
        db.query(TestRegistration)
        .join(TestRegistration.test)
        .join(TestRegistration.test_date)
        .filter(
            TestRegistration.user_id == user_id,
            Test.course_id == ctx.course.id,
        )
        .order_by(Test.running_number, TestDate.scheduled_at)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "student": student,
            "stats": stats,
            "enrollments": enrollments,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "registrations": registrations,
            "status_labels": STATUS_LABELS,
        }
    )
    return _templates().TemplateResponse(request, "courses/student_detail.html", base)


# ---- Course-run enrollments ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_run_view),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.course_run_id == course_run_id)
        .order_by(CourseRunEnrollment.enrolled_at)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    available = [cu for cu in course_users if cu.user_id not in enrolled_user_ids]
    available.sort(key=lambda cu: (cu.user.username or cu.user.email).lower())

    # For each enrolled participant, the runs of this course they could be moved
    # to: every other run of the course they are not already enrolled in
    # (Requirement 4).
    course_runs = list(ctx.course.course_runs)
    enrolled_run_ids_by_user: dict[int, set[int]] = {}
    user_ids = [e.user_id for e in enrollments]
    if user_ids:
        rows = (
            db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRun.course_id == ctx.course.id,
                CourseRunEnrollment.user_id.in_(user_ids),
            )
            .all()
        )
        for row in rows:
            enrolled_run_ids_by_user.setdefault(row.user_id, set()).add(row.course_run_id)

    move_targets: dict[int, list[CourseRun]] = {}
    for e in enrollments:
        held = enrolled_run_ids_by_user.get(e.user_id, set())
        move_targets[e.id] = [run for run in course_runs if run.id not in held]

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available,
            "move_targets": move_targets,
            "can_manage": can_manage_course(ctx, current_user),
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enroll/")
async def course_run_enroll(
    slug: str,
    course_run_id: int,
    request: Request,
    course_user_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_run_view),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    enrollments_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    if not can_manage_course(ctx, current_user):
        redirect = RedirectResponse(url=enrollments_url, status_code=302)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    course_user = db.get(CourseUser, course_user_id)
    if not course_user or course_user.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    existing = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == course_run_id,
            CourseRunEnrollment.user_id == course_user.user_id,
        )
        .first()
    )
    if not existing:
        db.add(
            CourseRunEnrollment(user_id=course_user.user_id, course_run_id=course_run_id)
        )
        db.commit()

    redirect = RedirectResponse(url=enrollments_url, status_code=302)
    add_flash(
        redirect,
        request,
        f"Enrolled {course_user.user.username} in {course_run.title}.",
        "success",
    )
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove/")
async def course_run_remove_enrollment(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_run_view),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    enrollments_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    if not can_manage_course(ctx, current_user):
        redirect = RedirectResponse(url=enrollments_url, status_code=302)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    username = enrollment.user.username
    db.delete(enrollment)
    db.commit()

    redirect = RedirectResponse(url=enrollments_url, status_code=302)
    add_flash(redirect, request, f"Removed {username} from {course_run.title}.", "success")
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move/")
async def course_run_move_enrollment(
    slug: str,
    course_run_id: int,
    enrollment_id: int,
    request: Request,
    target_run_id: int = Form(...),
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(require_run_view),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    enrollments_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
    if not can_manage_course(ctx, current_user):
        redirect = RedirectResponse(url=enrollments_url, status_code=302)
        add_flash(redirect, request, "Only instructors can change enrollments.", "error")
        return redirect

    course_run = db.get(CourseRun, course_run_id)
    if not course_run or course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # A participant is never enrolled in the same run twice (Requirement 4): if
    # they already hold the target run (or it is the run they are in), do
    # nothing. Otherwise move the enrollment, which preserves every previously
    # recorded test result (Requirement 3).
    already_enrolled = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.course_run_id == target_run_id,
            CourseRunEnrollment.user_id == enrollment.user_id,
        )
        .first()
    )
    username = enrollment.user.username
    if target_run_id != course_run_id and not already_enrolled:
        enrollment.course_run_id = target_run_id
        db.commit()

    redirect = RedirectResponse(url=enrollments_url, status_code=302)
    add_flash(redirect, request, f"Moved {username} to {target_run.title}.", "success")
    return redirect


# ---- Test dates (per run) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates(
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
async def course_run_test_dates_post(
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

    testdates_url = f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/"

    # Parse start datetime
    try:
        start_dt = datetime.strptime(f"{first_date} {first_time}", "%Y-%m-%d %H:%M")
    except ValueError:
        redirect = RedirectResponse(url=testdates_url, status_code=302)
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

    redirect = RedirectResponse(url=testdates_url, status_code=302)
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
        percentage = (
            reg.result.percentage
            if reg.result and reg.result.percentage is not None
            else ""
        )
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                percentage,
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
    """The participant's lowest-numbered test with no recorded passing result.

    A passing result is one where the participant attended and was graded as
    having passed. A test that was failed, missed, merely registered-for or
    ungraded does not count as passed. Returns ``None`` if every test of the
    course has a passing result for this participant.
    """
    passed_test_ids = {
        row[0]
        for row in (
            db.query(TestRegistration.test_id)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .join(Test, Test.id == TestRegistration.test_id)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == course.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .all()
        )
    }
    for test in course.tests:  # ordered by running_number
        if test.id not in passed_test_ids:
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

    participants = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    participants.sort(key=lambda cu: (cu.user.username or cu.user.email).lower())

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "tests": ctx.course.tests,
            "participants": participants,
        }
    )
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


def _resolve_test(
    db: Session, course: Course, user_id: int, test_id_raw: str
) -> tuple[Test | None, str | None]:
    """Resolve a submitted test selection to a course Test.

    An empty selection means "the participant's next not-yet-passed test". A
    given selection must be a test of this course. Returns ``(test, error)``.
    """
    test_id_raw = test_id_raw.strip()
    if not test_id_raw:
        test = _next_not_yet_passed_test(db, course, user_id)
        if test is None:
            return None, "Please choose a test — this participant has no next not-yet-passed test."
        return test, None
    if not test_id_raw.isdigit():
        return None, "Please choose a test."
    test = db.get(Test, int(test_id_raw))
    if not test or test.course_id != course.id:
        return None, "Please choose a test."
    return test, None


@router.post("/{slug}/instructor/test-dates/{test_date_id}/results/add")
async def test_results_add_participant(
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
    if not test_date or test_date.course_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    results_url = f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"

    course_user = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.user_id == participant_id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .first()
    )
    if not course_user:
        redirect = RedirectResponse(url=results_url, status_code=302)
        add_flash(redirect, request, "That participant is not part of this course.", "error")
        return redirect

    test, error = _resolve_test(db, ctx.course, participant_id, test_id)
    if error or test is None:
        redirect = RedirectResponse(url=results_url, status_code=302)
        add_flash(redirect, request, error or "Please choose a test.", "error")
        return redirect

    existing = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == participant_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if existing:
        redirect = RedirectResponse(url=results_url, status_code=302)
        add_flash(
            redirect,
            request,
            f"{course_user.user.username} is already registered for {test.title} on this date.",
            "error",
        )
        return redirect

    db.add(
        TestRegistration(
            user_id=participant_id,
            test_id=test.id,
            test_date_id=test_date_id,
        )
    )
    db.commit()

    redirect = RedirectResponse(url=results_url, status_code=302)
    add_flash(
        redirect,
        request,
        f"Registered {course_user.user.username} for {test.title}.",
        "success",
    )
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

    registration = db.get(TestRegistration, registration_id)
    if not registration or registration.test_date_id != test_date_id:
        raise HTTPException(status_code=404)

    results_url = f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/"

    test, error = _resolve_test(db, ctx.course, registration.user_id, test_id)
    if error or test is None:
        redirect = RedirectResponse(url=results_url, status_code=302)
        add_flash(redirect, request, error or "Please choose a test.", "error")
        return redirect

    # A registration is never a duplicate of another on the same date
    # (Requirement 9). Moving it to the test it is already for is a no-op.
    if test.id != registration.test_id:
        duplicate = (
            db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == registration.user_id,
                TestRegistration.test_id == test.id,
                TestRegistration.test_date_id == test_date_id,
                TestRegistration.id != registration.id,
            )
            .first()
        )
        if duplicate:
            redirect = RedirectResponse(url=results_url, status_code=302)
            add_flash(
                redirect,
                request,
                f"{registration.user.username} is already registered for {test.title} on this date.",
                "error",
            )
            return redirect

        # Re-point the registration; its recorded score, pass/fail, attendance
        # and note are left untouched (Requirement 6).
        registration.test_id = test.id
        db.commit()

    redirect = RedirectResponse(url=results_url, status_code=302)
    add_flash(
        redirect,
        request,
        f"Moved {registration.user.username}'s registration to {test.title}.",
        "success",
    )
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

    parsed: list[tuple[TestRegistration, bool, float | None, bool | None, str]] = []
    errors: list[str] = []

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage_str = str(form.get(percentage_key, "")).strip()
        passed_str = form.get(passed_key, "")
        notes = str(form.get(notes_key, ""))

        percentage: float | None = None
        if percentage_str:
            try:
                percentage = float(percentage_str)
            except ValueError:
                errors.append(f"Score for {reg.user.full_name} must be a number between 0 and 100.")
            else:
                if percentage < 0 or percentage > 100:
                    errors.append(
                        f"Score for {reg.user.full_name} must be between 0 and 100 (got {percentage_str})."
                    )

        passed: bool | None = None
        if passed_str == "true":
            passed = True
        elif passed_str == "false":
            passed = False

        parsed.append((reg, attended, percentage, passed, notes))

    if errors:
        # Reject the whole submission so no stored score is changed.
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        add_flash(redirect, request, " ".join(errors), "error")
        return redirect

    for reg, attended, percentage, passed, notes in parsed:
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
