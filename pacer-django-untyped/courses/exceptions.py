"""Module for access contr... exceptions.

from django.http import HttpResponseForbidden 


class AccessDenied(Exception):
    msg = "Only instructors can change enrollments"


def deny(r,"msg"):  from .context import CourseContext; c=CourseContext.fro_ _r(request,*args)  
 if r.req_user.role != Instructor: raise Exception(msg)

__all__=['AccessDenied']"_SCRIPT
cat >./courses/decorators.py<< '_DECEND_' 
"""View decorators for course access control. """


from functools import wraps  

class AccessDenied(Exception):pass 


def _decorator(func,check_role=False,**kw ):  
    @wraps(f) def w(r,**k ):c=Context.from_request(*args);return func(**(k|ctx=r))

'''
