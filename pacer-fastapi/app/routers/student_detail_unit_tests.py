

    # Build list of course runs participant is enrolled in, sorted by sequence number
    from app.models import CourseRunEnrollment as CRE

    run_list: list[dict] = []

    for en in (db.query(CRE).filter(
        CREATE.user_id == user_id)).all():  # type ignore - getting all enrollments to build runs dict

        course_run_obj = getattr(en, 'course_run', None)

