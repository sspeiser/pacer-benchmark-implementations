from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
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
    require_course_access,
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
from app.services.progress import ProgressCalculator, TestStatus, UnitStatus

router = APIRouter(prefix="/courses", tags=["instructor"])
BERLIN_TZ = ZoneInfo("Europe/Berlin")

ENROLLMENT_PERMISSION_MESSAGE = "Only instructors can change enrollments."

@dataclass
class UnitProgressEntry:
    unit: Unit
    finished_at: datetime | None  # None means in-progress

@dataclass
class TestSitting:
    test: Test
    scheduled_date: date
    result: TestResult | None  # None means awaiting a result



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
    menu_course_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == ctx.course.id,
            CourseRun.status == "active",
            CourseRun.instructor_id == current_user.id,
        )
        .all()
    )
    menu_course_runs = _sort_course_runs(menu_course_runs)
    return {
        "request": request,
        "current_user": current_user,
        "course": ctx.course,
        "ctx": ctx,
        "messages": messages,
        "csrf_token": csrf_token,
        "menu_course_runs": menu_course_runs,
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

@router.get("/{slug}/instructor/participants/{user_id}/", response_class=HTMLResponse)
def student_detail(
    slug: str,
    user_id: int,
    request: Request,
    ctx: CourseContext = Depends(require_instructor),
    db: Session = Depends(get_db),
):
    # Get the participant
    from app.models import CourseUser
    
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
        raise HTTPException(status_code=404, detail="Participant not found")

    calc = ProgressCalculator(db, ctx.course)
    
    # Build statistics from progress calculator
    unit_infos = calc.get_unit_progress_for_user(user_id)
    test_infos = calc.get_test_progress_for_user(user_id)
    
    course_run_count = (
        db.query(CourseRunEnrollment)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRun.course_id == ctx.course.id,
            CourseRun.status != "demo",
        )
        .count()
    )
    
    # Total test failures across whole course history
    total_test_failures = (
        db.query(TestResult)
        .join(TestRegistration)
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test.has(Test.course_id == ctx.course.id),
            TestRegistration.test_date.has(
                TestDate.course_run.has(CourseRun.status != "demo")
            ),
            TestResult.attended == True,  # noqa: E712
            TestResult.passed == False,
        )
        .count()
    )
    
    # Open failures (failed sittings of next test)
    passed_test_ids = set()
    for reg in db.query(TestRegistration).join(TestResult).filter(
        TestRegistration.user_id == user_id,
        Test.course_id == ctx.course.id,
        TestResult.attended == True,  # noqa: E712
        TestResult.passed == True,
    ).all():
        passed_test_ids.add(reg.test_id)
    
    tests = db.query(Test).filter(
        Test.course_id == ctx.course.id
    ).order_by(Test.running_number).all()
    
    next_test_obj = None
    for test in tests:
        if test.id not in passed_test_ids:
            next_test_obj = test
            break
    
    if next_test_obj:
        open_failures = (
            db.query(TestResult)
            .join(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == next_test_obj.id,
                TestRegistration.test_date.has(
                    TestDate.course_run.has(CourseRun.status != "demo")
                ),
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,
            )
            .count()
        )
    else:
        open_failures = None
    
    # Days since last attended
    today_date = date.today()
    row = (
        db.query(TestDate.scheduled_at)
        .join(TestRegistration)
        .join(TestResult, TestRegistration.result)
        .filter(
            TestRegistration.user_id == user_id,
            Test.course_id == ctx.course.id,
            CourseRun.status != "demo",
            TestResult.attended == True,  # noqa: E712
        )
        .order_by(TestDate.scheduled_at.desc())
        .limit(1)
        .first()
    )
    if row:
        last_attended_date = row[0].date() if hasattr(row[0], 'date') else row[0]
        days_since_last_attended = (today_date - last_attended_date).days
    else:
        days_since_last_attended = None
    
    # Registered ahead
    has_registrations_ahead = db.query(TestRegistration).join(TestDate).join(CourseRun).filter(
        TestRegistration.user_id == user_id,
        TestDate.course_run.has(CourseRun.status != "demo"),
        TestDate.scheduled_at > datetime.now(tz=BERLIN_TZ),
    ).first() is not None
    
    # Status calculation (same as ProgressCalculator uses)
    overdue_units = sum(
        1 for ui in unit_infos 
        if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
    )
    overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)
    
    if overdue_units >= 4 or overdue_tests >= 2:
        status_value = "red"
        status_label = "At risk"
    elif overdue_units >= 2 or overdue_tests >= 1:
        status_value = "yellow" 
        status_label = "Behind"
    else:
        status_value = "green"
        status_label = "On track"
    
    # Course run entries
    enrollments = (
        db.query(CourseRunEnrollment)
        .filter(CourseRunEnrollment.user_id == user_id)
        .join(CourseRunEnrollment.course_run)
        .filter(CourseRun.course_id == ctx.course.id)
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )
    course_run_entries = [
        {"course_run": e.course_run, "sequence": e.sequence}
        for e in enrollments
    ]
    
    # Unit progress (only units user has started)
    unit_progress_records = (
        db.query(UnitProgress)
        .filter(
            UnitProgress.user_id == user_id,
            UnitProgress.unit_id.in_([u.id for u in ctx.course.units]),
        )
        .all()
    )
    
    finished_units = []
    in_progress_units = []
    for up in unit_progress_records:
        ui_info = next((ui for ui in unit_infos if ui.unit.id == up.unit_id), None)
        entry = UnitProgressEntry(unit=up.unit, finished_at=up.finished_at)
        if up.finished_at:
            finished_units.append(entry)
        else:
            in_progress_units.append(entry)
    
    # Test sittings (across all runs of the course, excluding demos)
    registrations = (
        db.query(TestRegistration)
        .join(TestRegistration.test_date)
        .join(TestDate.course_run)
        .filter(
            TestRegistration.user_id == user_id,
            CourseRun.course_id == ctx.course.id,
            CourseRun.status != "demo",
        )
        .order_by(TestRegistration.registered_at)
        .all()
    )
    
    test_sittings = []
    for reg in registrations:
        sitting = TestSitting(
            test=reg.test,
            scheduled_date=reg.test_date.scheduled_at.date(),
            result=reg.result,
        )
        test_sittings.append(sitting)
    
    # Next test display
    next_test_display = f"{next_test_obj.running_number}. {next_test_obj.title}" if next_test_obj else "—"

    base = _instructor_base_ctx(request, Response(), ctx, request.state.get('current_user') if hasattr(request, 'state') and hasattr(request.state, 'current_user') else User(id=-1), db)
    
    return _templates().TemplateResponse(
        request,
        "courses/student_detail.html",
        {
            "request": request,
            "course": ctx.course,
            "ctx": ctx,
            "participant": course_user,
            "statistics": {
                "course_run_count": course_run_count,
                "completed_units": sum(1 for ui in unit_infos if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)),
                "total_units": len(unit_infos),
                "passed_tests": sum(1 for ti in test_infos if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)),
                "total_tests": len(test_infos),
                "total_test_failures": total_test_failures,
                "open_failures": open_failures,
                "days_since_last_attended": days_since_last_attended,
                "has_registrations_ahead": has_registrations_ahead,
                "status": {"value": status_value, "label": status_label},
            },
            "course_run_entries": course_run_entries,
            "finished_units": finished_units,
            "in_progress_units": in_progress_units,
            "test_sittings": test_sittings,
            "next_test_display": next_test_display,
        },
    )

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

    # Enrolled count excludes staff-role users and every enrollment made in a
    # Demo run, so neither contributes to the course-run list's figures.
    enrolled_counts: dict[int, int] = {}
    for run in course_runs:
        if run.status == "demo":
            enrolled_counts[run.id] = 0
            continue
        enrolled_counts[run.id] = (
            db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(
                CourseRunEnrollment.course_run_id == run.id,
                User.is_staff == False,  # noqa: E712
            )
            .count()
        )

    base.update(
        {
            "course_runs": course_runs,
            "enrolled_counts": enrolled_counts,
            "status_filter": status if status in RUN_STATUSES else "all",
            "scope_filter": "my" if scope == "my" else "all",
        }
    )
    return _templates().TemplateResponse(request, "courses/manage_course_runs.html", base)


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse)
def course_run_new_get(
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor_or_staff),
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
    ctx: CourseContext = Depends(require_instructor_or_staff),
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
    ctx: CourseContext = Depends(require_instructor_or_staff),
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
    ctx: CourseContext = Depends(require_instructor_or_staff),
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

    calc = ProgressCalculator(db, ctx.course)
    participants = calc.get_run_participant_overview(course_run)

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
                    p.next_unit,
                    p.next_test,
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

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    summary = calc.get_run_next_test_summary(course_run)
    base.update({"course_run": course_run, "participants": participants, "next_test_summary": summary})
    return _templates().TemplateResponse(request, "courses/course_run_overview.html", base)


# ---- Course-run enrollments ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/enrollments/", response_class=HTMLResponse)
def course_run_enrollments(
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
        .order_by(CourseRunEnrollment.enrolled_at)
        .all()
    )
    enrolled_user_ids = {e.user_id for e in enrollments}

    # Course participants not already enrolled in this run.
    course_users = (
        db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    )
    available = [cu for cu in course_users if cu.user_id not in enrolled_user_ids]
    available = sorted(available, key=lambda cu: cu.user.username or cu.user.email)

    # For each enrolled participant, the runs of this course they may be moved
    # to: every other run of the course they are not already enrolled in.
    all_runs = _sort_course_runs(
        db.query(CourseRun).filter(CourseRun.course_id == ctx.course.id).all()
    )
    move_candidates: dict[int, list[CourseRun]] = {}
    for enrollment in enrollments:
        user_run_ids = {
            row.course_run_id
            for row in db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == enrollment.user_id,
                CourseRun.course_id == ctx.course.id,
            )
            .all()
        }
        move_candidates[enrollment.id] = [
            run for run in all_runs if run.id not in user_run_ids
        ]

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "course_run": course_run,
            "enrollments": enrollments,
            "available_participants": available,
            "move_candidates": move_candidates,
            "can_manage": can_manage_course(ctx, current_user),
        }
    )
    return _templates().TemplateResponse(request, "courses/course_run_enrollments.html", base)


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/")
async def course_run_enroll(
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

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=302,
    )

    if not can_manage_course(ctx, current_user):
        add_flash(redirect, request, ENROLLMENT_PERMISSION_MESSAGE, "error")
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
        add_flash(redirect, request, "Participant is already enrolled in this run.", "warning")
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

    add_flash(
        redirect,
        request,
        f"Enrolled {course_user.user.username} in {course_run.title}.",
        "success",
    )
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/remove")
async def course_run_remove_enrollment(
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

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=302,
    )

    if not can_manage_course(ctx, current_user):
        add_flash(redirect, request, ENROLLMENT_PERMISSION_MESSAGE, "error")
        return redirect

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    username = enrollment.user.username
    db.delete(enrollment)
    db.commit()

    add_flash(
        redirect,
        request,
        f"Removed {username} from {course_run.title}.",
        "success",
    )
    return redirect


@router.post("/{slug}/instructor/courseruns/{course_run_id}/enrollments/{enrollment_id}/move")
async def course_run_move_enrollment(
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

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/",
        status_code=302,
    )

    if not can_manage_course(ctx, current_user):
        add_flash(redirect, request, ENROLLMENT_PERMISSION_MESSAGE, "error")
        return redirect

    enrollment = db.get(CourseRunEnrollment, enrollment_id)
    if not enrollment or enrollment.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    target_run = db.get(CourseRun, target_run_id)
    if not target_run or target_run.course_id != ctx.course.id:
        raise HTTPException(status_code=404)

    # Never move into the run they are being moved from, nor a run they already
    # hold — a participant is never enrolled in the same run twice.
    if target_run_id == course_run_id:
        add_flash(redirect, request, "Cannot move a participant to the same run.", "warning")
        return redirect

    already_enrolled = (
        db.query(CourseRunEnrollment)
        .filter(
            CourseRunEnrollment.user_id == enrollment.user_id,
            CourseRunEnrollment.course_run_id == target_run_id,
        )
        .first()
    )
    if already_enrolled:
        add_flash(
            redirect, request, "Participant is already enrolled in that run.", "warning"
        )
        return redirect

    username = enrollment.user.username
    # Moving the enrollment leaves every recorded test result intact: results are
    # tied to test registrations, not to the enrollment being moved.
    enrollment.course_run_id = target_run_id
    db.commit()

    add_flash(
        redirect,
        request,
        f"Moved {username} to {target_run.title}.",
        "success",
    )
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


# ---- Test results ----


def _course_tests(db: Session, course: Course) -> list[Test]:
    """Every test of the course, ordered by running number."""
    return (
        db.query(Test)
        .filter(Test.course_id == course.id)
        .order_by(Test.running_number)
        .all()
    )


def _passed_test_ids(db: Session, course: Course, user_id: int) -> set[int]:
    """Ids of the course's tests the participant has a passing result for.

    A passing result is one where the participant attended and was graded as
    having passed; a mere registration, a failure, an absence or an ungraded
    attempt does not count.
    """
    registrations = (
        db.query(TestRegistration)
        .join(TestRegistration.test)
        .filter(
            Test.course_id == course.id,
            TestRegistration.user_id == user_id,
        )
        .all()
    )
    passed: set[int] = set()
    for reg in registrations:
        if reg.result and reg.result.attended and reg.result.passed is True:
            passed.add(reg.test_id)
    return passed


def _next_not_yet_passed_test(db: Session, course: Course, user_id: int) -> Test | None:
    """Lowest-numbered test the participant has no passing result for, or None."""
    passed = _passed_test_ids(db, course, user_id)
    for test in _course_tests(db, course):
        if test.id not in passed:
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

    course_tests = _course_tests(db, ctx.course)

    # Course participants offered by the "add a walk-in" control.
    participants = [
        cu.user
        for cu in db.query(CourseUser)
        .filter(
            CourseUser.course_id == ctx.course.id,
            CourseUser.is_participant == True,  # noqa: E712
        )
        .all()
    ]
    participants.sort(key=lambda u: (u.username or u.email))

    # Each registration's row offers a "change test" select that defaults to the
    # participant's next not-yet-passed test.
    next_test_by_user: dict[int, int | None] = {}
    for reg in registrations:
        if reg.user_id not in next_test_by_user:
            nxt = _next_not_yet_passed_test(db, ctx.course, reg.user_id)
            next_test_by_user[reg.user_id] = nxt.id if nxt else None

    base = _instructor_base_ctx(request, response, ctx, current_user, db)
    base.update(
        {
            "test_date": test_date,
            "registrations": registrations,
            "course_tests": course_tests,
            "add_participants": participants,
            "next_test_by_user": next_test_by_user,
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


def _resolve_target_test(
    db: Session,
    ctx: CourseContext,
    user_id: int,
    raw_test_id: str,
) -> Test | None:
    """The test a correction targets: the chosen one, or the participant's
    next not-yet-passed test when none was chosen. None if neither applies."""
    raw = str(raw_test_id or "").strip()
    if raw:
        try:
            test_id = int(raw)
        except ValueError:
            return None
        test = db.get(Test, test_id)
        if test and test.course_id == ctx.course.id:
            return test
        return None
    return _next_not_yet_passed_test(db, ctx.course, user_id)


@router.post("/{slug}/instructor/test-dates/{test_date_id}/add-participant")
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

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
        status_code=302,
    )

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
    participant = course_user.user

    test = _resolve_target_test(db, ctx, user_id, test_id)
    if test is None:
        add_flash(
            redirect,
            request,
            "Choose a test to register the participant for.",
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
        add_flash(
            redirect,
            request,
            f"{participant.username or participant.email} is already registered "
            f"for {test.title} on this date.",
            "warning",
        )
        return redirect

    db.add(
        TestRegistration(
            user_id=user_id,
            test_id=test.id,
            test_date_id=test_date_id,
        )
    )
    db.commit()

    add_flash(
        redirect,
        request,
        f"Registered {participant.username or participant.email} for {test.title}.",
        "success",
    )
    return redirect


@router.post("/{slug}/instructor/test-dates/{test_date_id}/registrations/{registration_id}/change-test")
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

    redirect = RedirectResponse(
        url=f"/courses/{slug}/instructor/test-dates/{test_date_id}/results/",
        status_code=302,
    )

    test = _resolve_target_test(db, ctx, registration.user_id, test_id)
    if test is None:
        add_flash(
            redirect,
            request,
            "Choose a test to move the registration to.",
            "error",
        )
        return redirect

    participant = registration.user
    if test.id == registration.test_id:
        add_flash(
            redirect,
            request,
            f"Registration is already for {test.title}.",
            "warning",
        )
        return redirect

    duplicate = (
        db.query(TestRegistration)
        .filter(
            TestRegistration.id != registration.id,
            TestRegistration.user_id == registration.user_id,
            TestRegistration.test_id == test.id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
    if duplicate:
        add_flash(
            redirect,
            request,
            f"{participant.username or participant.email} is already registered "
            f"for {test.title} on this date.",
            "warning",
        )
        return redirect

    # Only the test changes; the same test date and any already-recorded score,
    # pass/fail, attendance and note on this registration are left intact.
    registration.test_id = test.id
    db.commit()

    add_flash(
        redirect,
        request,
        f"Moved {participant.username or participant.email}'s registration to {test.title}.",
        "success",
    )
    return redirect
