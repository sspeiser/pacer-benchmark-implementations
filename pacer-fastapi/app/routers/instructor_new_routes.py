

# ---- Course run overview (run-specific participant roster) ----

@router.get("/{slug}/instructor/courseruns/{course_run_id}/overview/")
def course_run_overview_get(
    slug: str,
    course_run_id: int,
    request: Request,
    response: Response,
    ctx: CourseContext = Depends(require_instructor),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = _instructor_base_ctx(request, response, ctx, current_user, db)
