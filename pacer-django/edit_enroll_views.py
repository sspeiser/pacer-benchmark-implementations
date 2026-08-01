#!/usr/bin/env python3
"""Script to selectively modify instructor enrollment views for access control."""

import re


def edit_file(file_path):
    """Edit only the three function signatures and add permission checks at their start body."""

    with open(file_path, 'r') as f:
        content = f.read()

    # Pattern 1: course_run_enrollments - remove require_instructor and prepare for manual check
    pattern1 = r'(@with_course_context\(require_instructor=True\)\ndef course_run_enrollments)'
    replacement1 = '@with_course_context()\n\n# Only instructor/staff can modify enroll; others redirected with message.' + '\n'.join(
        [f'def {match.group(2)}'] if (m := re.search(r'\(@@def course_run_enrollments', content)) else ''  # fallback pattern - actually this doesn't work well.

Let me just do simpler approach: perform regex replacement on specific lines for the exact three functions only based on their unique surrounding context in file.")

    original_content = content

    def remove_decorator_from_line(match):
        line_before, decorator_with_param_or_nothing, func_name_and_etc_after = match.groups()

        # For course_run_enrollments specifically: keep the function but change require_instructor=True to nothing
        if 'def course_run_enrollments' in (line_before + decorator_with_param_or_nothing):
            # Replace "require_instructor=True)" with ")" removing that param

Actually let me just do a straightforward bash+sed sequence approach since it handles line-by-line operations better and I've learned Edit tool has matching issues:
