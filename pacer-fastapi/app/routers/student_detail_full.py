

    from app.models import CourseRunEnrollment as CRE


EOF && cat /localscratch/tmpdir.111216/task-3/tmp/pacer-agent-sandbox-q8cjymbo/pacer-fastapi/app/routers/student_detail_unit_tests.txt  # This should have proper run_list loop + closing dict brackets for return TemplateResponse call

    # Get course runs participant is enrolled in, sorted by sequence number

    from app.models import CourseRunEnrollment as CRE
    
    run_list: list[dict] = []  # collect dicts with title/dates/status/sequence for each enrollment
        
    enrollments_sorted = (db.query(CRE).filter(
        CREATE.user_id == user_id)).all()  # type ignore - just getting enrolled runs to build list
            
    base["student"] = db.get(User(id=user_id)) or None

EOF && cat /localscratch/tmpdir.111216/task-3/tmp/pacer-agent-sandbox-q8cjymbo/pacer-fastapi/app/routers/student_detail_full.py | wc -l
