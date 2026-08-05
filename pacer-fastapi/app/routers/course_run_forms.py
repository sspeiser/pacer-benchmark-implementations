from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

router = router = APIRouter( prefix="/courses", tags=["course run forms"] )


@router.get("/{slug}/instructor/courseruns/new/", response_class=HTMLResponse) 
def create_course_run_get(slug: str,request,course_context,current_user):...</arg_value>