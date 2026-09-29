from __future__ import annotations

import csv
import io
import json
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
    require_instructor,
    require_instructor_or_staff,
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
from app.services.courseruns import (
    COURSE_LEVELS,
    STUDY_PROGRAMS,
    instructor_candidates,
    parse_run_fields,
)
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


# ---- Course-run list ----

@router.get("/{slug}/instructor/courseruns/", response_class=HTMLResponse)
def course_run_list(
    request: Request,
    response: Response,
    status: str = "all",
    scope: str = "all",
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)

    query = db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id)
    if status in ("active", "completed", "demo"):
        query = query.filter(CourseRun.status == status)
    if scope == "my":
        query = query.filter(CourseRun.instructor_id == current_user.id)

    # Semester descending (unset last), then study program ascending, then
    # course level ascending.
    course_runs = query.order_by(
        CourseRun.semester.desc().nulls_last(),
        CourseRun.study_program.asc().nulls_last(),
        CourseRun.course_level.asc().nulls_last(),
    ).all()

    # Enrolled participants per run (every enrollment counts at this stage).
    run_ids = [run.id for run in course_runs]
    enrollment_counts: dict[int, int] = {}
    if run_ids:
        rows = (
            db.query(CourseRunEnrollment.course_run_id, func.count(CourseRunEnrollment.id))
            .filter(CourseRunEnrollment.course_run_id.in_(run_ids))
            .group_by(CourseRunEnrollment.course_run_id)
            .all()
        )
        enrollment_counts = {run_id: count for run_id, count in rows}

    base.update(
        {
            "course_runs": course_runs,
            "enrollment_counts": enrollment_counts,
            "status_filter": status,
            "scope_filter": scope,
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_list.html", base)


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


# ---- Course-run create form ----

def _run_form_render(
    request: Request,
    response: Response,
    ctx: CourseContext,
    current_user: User,
    db: Session,
    *,
    heading: str,
    submit_label: str,
    form_action: str,
    values: dict[str, str],
    errors: list[str],
    study_program_options: list[str],
    course_level_options: list[str],
    candidates: list[User],
) -> dict:
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "heading": heading,
            "submit_label": submit_label,
            "form_action": form_action,
            "form_values": values,
            "errors": errors,
            "study_program_options": study_program_options,
            "course_level_options": course_level_options,
            "candidates": candidates,
        }
    )
    return base


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_new_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _run_form_render(
        request, response, ctx, current_user, db,
        heading="Create course run",
        submit_label="Create course run",
        form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/new/",
        values={},
        errors=[],
        study_program_options=list(STUDY_PROGRAMS),
        course_level_options=list(COURSE_LEVELS),
        candidates=instructor_candidates(db, ctx.course),
    )
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


@router.post("/{slug}/instructor/courseruns/new/")
async def course_run_new_post(
    slug: str,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    form = {key: str(value) for key, value in (await request.form()).items()}
    if not verify_csrf_token(request, form.get("csrf_token") or ""):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    fields, errors = parse_run_fields(form)

    if errors:
        base = _run_form_render(
            request, response, ctx, current_user, db,
            heading="Create course run",
            submit_label="Create course run",
            form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/new/",
            values=form,
            errors=errors,
            study_program_options=list(STUDY_PROGRAMS),
            course_level_options=list(COURSE_LEVELS),
            candidates=instructor_candidates(db, ctx.course),
        )
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    run = CourseRun(
        course_id=ctx.course.id,
        title=fields["title"],
        semester=fields["semester"],
        study_program=fields["study_program"],
        course_level=fields["course_level"],
        instructor_id=fields["instructor_id"],
        status=fields["status"],
        start_date=fields["start_date"],
        end_date=fields["end_date"],
        weeks=fields["weeks"],
        excluded_weeks=json.dumps(fields["excluded_weeks"]),
        test_date_count=fields["test_date_count"],
    )
    db.add(run)
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_CREATE", "course_run", run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run created.", "success")
    return redirect


# ---- Course-run edit form ----

def _get_run_for_course(db: Session, course_run_id: int, course: Course) -> CourseRun:
    run = db.get(CourseRun, course_run_id)
    if not run or run.course_id != course.id:
        raise HTTPException(status_code=404, detail="Course run not found")
    return run


@router.get("/{slug}/instructor/courseruns/{course_run_id}/edit/", response_class=HTMLResponse)
def course_run_edit_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = _get_run_for_course(db, course_run_id, ctx.course)

    try:
        excluded = json.loads(run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    values = {
        "title": run.title or "",
        "semester": run.semester or "",
        "study_program": run.study_program or "",
        "course_level": run.course_level or "",
        "instructor": str(run.instructor_id) if run.instructor_id else "",
        "status": run.status or "active",
        "start_date": run.start_date.isoformat(),
        "end_date": run.end_date.isoformat(),
        "weeks": str(run.weeks),
        "excluded_weeks": ", ".join(str(w) for w in excluded if isinstance(w, int)),
        "test_date_count": str(run.test_date_count),
    }

    base = _run_form_render(
        request, response, ctx, current_user, db,
        heading="Edit course run",
        submit_label="Save changes",
        form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/{run.id}/edit/",
        values=values,
        errors=[],
        study_program_options=_value_options(STUDY_PROGRAMS, run.study_program),
        course_level_options=_value_options(COURSE_LEVELS, run.course_level),
        candidates=_edit_candidates(db, ctx.course, run),
    )
    base["course_run"] = run
    return _templates().TemplateResponse(request, "courses/course_run_form.html", base)


def _value_options(allowed: list[str], current: str | None) -> list[str]:
    options = list(allowed)
    if current and current not in options:
        options = [current, *options]
    return options


def _edit_candidates(db: Session, course: Course, run: CourseRun) -> list[User]:
    candidates = instructor_candidates(db, course)
    if run.instructor_id is not None and all(c.id != run.instructor_id for c in candidates):
        # The currently assigned instructor is always among the options.
        assigned = db.get(User, run.instructor_id)
        if assigned is not None:
            candidates = [assigned, *candidates]
    return candidates


@router.post("/{slug}/instructor/courseruns/{course_run_id}/edit/")
async def course_run_edit_post(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    form = {key: str(value) for key, value in (await request.form()).items()}
    if not verify_csrf_token(request, form.get("csrf_token") or ""):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    run = _get_run_for_course(db, course_run_id, ctx.course)
    fields, errors = parse_run_fields(form)

    if errors:
        base = _run_form_render(
            request, response, ctx, current_user, db,
            heading="Edit course run",
            submit_label="Save changes",
            form_action=f"/courses/{ctx.course.slug}/instructor/courseruns/{run.id}/edit/",
            values=form,
            errors=errors,
            study_program_options=_value_options(STUDY_PROGRAMS, run.study_program),
            course_level_options=_value_options(COURSE_LEVELS, run.course_level),
            candidates=_edit_candidates(db, ctx.course, run),
        )
        base["course_run"] = run
        return _templates().TemplateResponse(request, "courses/course_run_form.html", base)

    run.title = fields["title"]
    run.semester = fields["semester"]
    run.study_program = fields["study_program"]
    run.course_level = fields["course_level"]
    run.instructor_id = fields["instructor_id"]
    run.status = fields["status"]
    run.start_date = fields["start_date"]
    run.end_date = fields["end_date"]
    run.weeks = fields["weeks"]
    run.excluded_weeks = json.dumps(fields["excluded_weeks"])
    run.test_date_count = fields["test_date_count"]
    db.commit()
    log_activity(db, current_user.id, ctx.course.id, "COURSE_RUN_UPDATE", "course_run", run.id)

    redirect = RedirectResponse(url=f"/courses/{slug}/instructor/courseruns/", status_code=303)
    add_flash(redirect, request, "Course run updated.", "success")
    return redirect


# ---- Run test dates ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/testdates/", response_class=HTMLResponse)
def course_run_test_dates(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = _get_run_for_course(db, course_run_id, ctx.course)

    test_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == run.id)
        .order_by(TestDate.scheduled_at)
        .all()
    )

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": run,
            "test_dates": test_dates,
            "tests": ctx.course.tests,
            "generate_action": f"/courses/{ctx.course.slug}/instructor/courseruns/{run.id}/create-test-dates/",
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_test_dates.html", base)

@router.get("/{slug}/instructor/courseruns/{course_run_id}/create-test-dates/")
def create_test_dates_get(
    slug: str,
    course_run_id: int,
    ctx: CourseContext = Depends(require_instructor_or_staff),
):
    # The generation form now lives on the run's own test-dates page.
    return RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/testdates/", status_code=302
    )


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
    ctx: CourseContext = Depends(require_instructor_or_staff),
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
        percentage = reg.result.percentage if reg.result else None
        writer.writerow(
            [
                reg.user.full_name,
                reg.user.email,
                reg.test.title if reg.test else "",
                reg.registered_at.strftime("%d.%m.%Y %H:%M"),
                "" if percentage is None else percentage,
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

    errors: list[str] = []

    for reg in registrations:
        attended_key = f"attended_{reg.id}"
        percentage_key = f"percentage_{reg.id}"
        passed_key = f"passed_{reg.id}"
        notes_key = f"notes_{reg.id}"

        attended = attended_key in form
        percentage_str = str(form.get(percentage_key, "") or "")
        passed_str = str(form.get(passed_key, "") or "")
        notes = str(form.get(notes_key, "") or "")

        percentage: float | None = None
        if percentage_str.strip():
            try:
                percentage = float(percentage_str)
            except ValueError:
                errors.append(f"Score for {reg.user.full_name} is not a valid number and was not saved.")
                continue
            if not 0.0 <= percentage <= 100.0:
                errors.append(
                    f"Score for {reg.user.full_name} must be between 0 and 100 and was not saved."
                )
                continue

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

    if errors:
        db.rollback()
        redirect = RedirectResponse(
            url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
        )
        for message in errors:
            add_flash(redirect, request, message, "error")
        return redirect

    db.commit()

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/", status_code=302
    )
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect
