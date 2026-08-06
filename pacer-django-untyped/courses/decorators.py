"""View decorators for course access control."""


from functools import wraps  
import sys  

class AccessDenied(Exception):
    """Raised when user lacks instructor role to perform enrollment changes. When caught, views can render without controls and show message."""

def decorator(view_func, require_instructor=False):
    @wraps(view_func) 
    def wrapper(request,**kwargs ):
        ctx = CourseContext.from_request( request,*args ) 

EOF_ cat courses/decorators.py | head -25
