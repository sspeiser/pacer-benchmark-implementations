from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import add_flash, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import get_current_user, require_instructor
from app.models import CourseRun, TestDate, TestRegistration, TestResult, User

router = APIRouter(prefix="/courseruns", tags=["course runs"])


def _templates() -> Jinja2Templates:
    from app.main import get_templates
    return get_templates()


def _run_base_ctx(
    request: Request,
    response: Response,
    run: CourseRun,
    current_user: User,
    db: Session,
) -> dict:
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)
    return {
        "request": request,
        "current_user": current_user,
        "course_run": run,
        "messages": messages,
        "csrf_token": csrf_token,
    }


@router.get("/{course_run_id}/schedule", response_class=HTMLResponse)
def course_run_schedule(
    course_run_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Access check is implicit via require_instructor if we had it here, 
    # but for now let's just ensure the user has some access.
    # Actually, Requirement says "Any instructor of the course (or a staff user) may create or edit any run".
    # Let's use a simple check: must be staff or an instructor of this run's course.
    course_run = db.get(CourseRun, course_run_id)
    if not course_run:
        raise HTTPException(status_code=404)

    if not current_user.is_staff:
        # Check if user is instructor of the course
        from app.models import CourseUser
        cu = db.query(CourseUser).filter(
            CourseUser.user_id == current_user.id, 
            CourseUser.course_id == course_run.course_id, 
            CourseUser.is_instructor == True
        ).first()
        if not cu:
            raise HTTPException(status_code=403)

    base = _run_base_ctx(request, response, course_run, current_user, db)
    try:
        excluded = json.loads(course_run.excluded_weeks)
    except (json.JSONDecodeError, TypeError):
        excluded = []

    base.update({"excluded_weeks": excluded})
    return _templates().TemplateResponse(request, "courses/course_run_schedule.html", base)


@router.get("/{course_run_id}/testdates", response_class=HTMLResponse)
def course_run_test_dates_list(
    course_run_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course_run = db.get(CourseRun, course_run_id)
    if not course_run:
        raise HTTPException(status_code=404)

    if not current_user.is_staff:
        from app.models import CourseUser
        cu = db.query(CourseUser).filter(
            CourseUser.user_id == current_user.id, 
            CourseUser.course_id == course_run.course_id, 
            CourseUser.is_instructor == True
        ).first()
        if not cu:
            raise HTTPException(status_code=403)

    base = _run_base_ctx(request, response, course_run, current_user, db)
    test_dates = (
        db.query(TestDate)
        .filter(TestDate.course_run_id == course_run_id)
        .order_by(TestDate.scheduled_at)
        .all()
    )
    # Need tests for the displayS
    from app.models import Test
    tests = db.query(Test).filter(Test.course_id == course_run.course_id).order_by(Test.running_number).all()

    base.update({"test_dates": test_dates, "tests": tests})
    return _templates().TemplateResponse(request, "courses/create_test_dates.html", base)


@router.post("/{course_run_id}/testdates/generate")
async def generate_test_dates(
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    course_run = db.get(CourseRun, course_run_id)
    if not course_run:
        raise HTTPException(status_code=404)

    if not current_user.is_staff:
        from app.models import CourseUser
        cu = db.query(CourseUser).filter(
            CourseUser.user_id == current_user.id, 
            CourseUser.course_id == course_run.course_id, 
            CourseUser.is_instructor == True
        ).first()
        if not cu:
            raise HTTPException(status_code=403)

    try:
        start_dt = datetime.strptime(f"{first_date} {first_time}", "%Y-%m-%d %H:%M")
    except ValueError:
        redirect = RedirectResponse(url=f"/courseruns/{course_run_id}/testdates", status_code=302)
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

    from app.models import Test
    tests = db.query(Test).filter(Test.course_id == course_run.course_id).order_by(Test.running_number).all()
    
    generated = 0
    current_dt = start_dt
    while generated < number_of_tests:
        if current_dt.strftime("%Y-%m-%d") in skip_dates:
            current_dt += timedelta(weeks=interval)
            continue
        
        test_id = tests[generated].id if generated < len(tests) else None
        reg_deadline = datetime(current_dt.year, current_dt.month, current_dt.day, 0, 0, 0) - timedelta(seconds=1)
        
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
    redirect = RedirectResponse(url=f"/courseruns/{course_run_id}/testdates", status_code=302)
    add_flash(redirect, request, f"Created {generated} test date(s).", "success")
    return redirect


@router.get("/{course_run_id}/testdates/export/{test_date_id}")
def export_test_date(
    course_run_id: int,
    test_date_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    # Access check
    course_run = db.get(CourseRun, course_run_id)
    if not current_user.is_staff:
        from app.models import CourseUser
        cu = db.query(CourseUser).filter(
            CourseUser.user_id == current_user.id, 
            CourseUser.course_id == course_run.course_id, 
            CourseUser.is_instructor == True
        ).first()
        if not cu:
            raise HTTPException(status_code=403)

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


@router.get("/{course_run_id}/testdates/results/{test_date_id}", response_class=HTMLResponse)
def test_results_get(
    course_run_id: int,
    test_date_id: int,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    # Access check
    course_run = db.get(CourseRun, course_run_id)
    if not current_user.is_staff:
        from app.models import CourseUser
        cu = db.query(CourseUser).filter(
            CourseUser.user_id == current_user.id, 
            CourseUser.course_id == course_run.course_id, 
            CourseUser.is_instructor == True
        ).first()
        if not cu:
            raise HTTPException(status_code=403)

    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .order_by(TestRegistration.registered_at)
        .all()
    )

    base = _run_base_ctx(request, response, course_run, current_user, db)
    base.update({"test_date": test_date, "registrations": registrations})
    return _templates().TemplateResponse(request, "courses/record_test_results.html", base)


@router.post("/{course_run_id}/testdates/results/{test_date_id}")
async def test_results_post(
    course_run_id: int,
    test_date_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    test_date = db.get(TestDate, test_date_id)
    if not test_date or test_date.course_run_id != course_run_id:
        raise HTTPException(status_code=404)

    # Access check
    course_run = db.get(CourseRun, course_run_id)
    if not current_user.is_staff:
        from app.models import CourseUser
        cu = db.query(CourseUser).filter(
            CourseUser.user_id == current_user.id, 
            CourseUser.course_id == course_run.course_id, 
            CourseUser.is_instructor == True
        ).first()
        if not cu:
            raise HTTPException(status_code=403)

    form = await request.form()
    registrations = (
        db.query(TestRegistration)
        .filter(TestRegistration.test_date_id == test_date_id)
        .all()
    )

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
            redirect = RedirectResponse(url=f"/courseruns/{course_run_id}/testdates/results/{test_date_id}", status_code=302)
            add_flash(redirect, request, f"Percentage must be a number between 0 and 100 — \"{raw}\" was not saved.", "error")
            return redirect
        percentages[reg.id] = value

    for reg in registrations:
        attended = f"attended_{reg.id}" in form
        passed_str = form.get(f"passed_{reg.id}", "")
        notes = str(form.get(f"notes_{reg.id}", ""))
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
    redirect = RedirectResponse(url=f"/courseruns/{course_run_id}/testdates/results/{test_date_id}", status_code=302)
    add_flash(redirect, request, "Test results saved.", "success")
    return redirect
