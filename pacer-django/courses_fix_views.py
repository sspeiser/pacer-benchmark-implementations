#!/usr/bin/env python3
"""Script to add R11 enrollment access control restrictions."""

import re

with open('courses/views.py', 'r') as f:
    content = f.read()

# Fix unenroll docstring and add permission check after it's asserted ctx is not None
unenroll_docfix_old = '''def unenroll_from_course_run(
    request: HttpRequest, slug: str, enrollment_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Unenroll from a course run (only if no test registrations).

    Requires instructor/staff authorization.\n\n Prevents unenrollment'''
        
unenroll_docfix_new = '''def unenroll_from_course_run(
    request: HttpRequest, slug: str, enrollment_id: int, ctx: CourseContext | None = None
) -> HttpResponseRedirect:
    """
    Unenroll from a course run (only if no test registrations).

    Requires instructor/staff authorization.\n\n Prevents unenrollment'''  

def check_and_fix_unenroll(text):
    # Replace malformed docstring and add permission check
    pattern = r'"""[^"]*Requires.*?staff\.authorization\.\(R11\)\\.?\n\s*"(.*)"""\s*\n*(.*?)assert ctx is not None'
    
# Actually, simpler approach: just find exact text to replace around unenroll function
