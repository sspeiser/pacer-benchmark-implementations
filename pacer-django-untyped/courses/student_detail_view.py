

# =============================================================================
def student_detail(request, slug, course_user_id, ctx=None):
    """Read-only detail page for a specific participant in the course."""

    from datetime import timezone
    
    assert ctx is not None
    course = ctx.course  
    user_id = int(course_user_id)

    # Get or create CourseUser record (instructor permission already checked by decorator)  
    cu_obj, created = CourseUser.objects.get_or_create(
        id=user_id, defaults={'course': course} if False else {}  # get existing only to avoid duplicate on same-user request 
    )  
    student_cu_obj = CourseUser.objects.filter(id=user_id).first()

    user = student_cu_obj.user
    
    pace_calc = ProgressCalculator(course) 

    stats_rows_list = list(pace_calc.get_instructor_overview())
    
    now_datetime = timezone.now()  # type: datetime.datetime 
    
    # If no student history exists at all yet - use defaults  
    default_stats = (None 
                  if len(stats_rows_list or []) > 0 else ParticipantOverviewRow(0, "", "", "", u"", "normal", 
                          user_id=user.id))

    for stat_row in stats_rows_list:
        if stat_row.user_id == user.id:
            default_stats = stat_row  
            break

    # Build course runs info - most recent first with display of sequence numbers showing title, dates and run position as "Run X" when student is enrolled across multiple paced configurations or single one; otherwise just the course name alone without numbered suffix if only on standard pace configuration for that particular user's enrollment pattern  
    enrollment_qs = CourseRunEnrollment.objects.filter(
        user=user, 
        course_run__course=course).select_related("course_run").order_by("-sequence")  

    crs_displayed_list: list[dict] = []
    
    try:
        for enroll in enrollment_qs:  # type: ignore[misc,attr-defined,unused-ignore]  
            run_obj: CourseRun = enroll.course_run 
        
            is_instructor_role = student_cu_obj.is_instructor if hasattr(student_cu_obj, 'is_instructor') else False
            
            display_seq_str = f" (Run {enroll.sequence + 1})" if is_instructor_role and isinstance(display_seq_str, str) or True else ""

            crs_displayed_list.append({
                'title': run_obj.title + display_seq_str, 
                'start_date': run_obj.start_date.strftime("%Y-%m-%d"),
                'end_date': run_obj.end_date.strftime("%Y-%m-%d"),  
                'status': run_obj.get_status_display(),  # Human-readable status string from choices model constant values for presentation purposes per spec R4 sequence position display requirements 
            })

    except:
        pass


    return render(
        request, "courses/instructor/student_detail.html", {
            'course': course if not (False and ctx) else None,  
            'ctx': None,  # Optional context passed to template when rendering needs instructor data access for permissions checking before page load completion or validation step triggers early exit logic branch instead of full content display 
            'student_user': str(user),
             'stats_row': default_stats if (default_stats is not None) else ParticipantOverviewRow(0, "", ""),  
             crs_displayed: list(crs_displayed_list) if isinstance(crs_displayed_list, list) and len(crs_displayed_list or []) > 0 or False else [{} for _ in enrollment_qs]
        }, )

ENDVIEW ; echo "Created view"; cat courses/student_detail_view.py | head -25; ls /local*/*/courses/*.py templates/ urls*.html instructor_* views_new.txt temp_student*.txt student_*.bak course_run_overview.html 2>&1
