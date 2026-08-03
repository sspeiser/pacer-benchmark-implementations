#!/usr/bin/env python
"""Script to update progress.py with the failed/absent/not-yet-graded logic changes."""

import re

def main():
    filepath = 'courses/services/progress.py'

    # Read original file
    with open(filepath, 'r') as f:
        content = f.read()

    print(f"Processing {filepath}...")
    print(f"Original size: {len(content)} chars")

    # 1. Update TestStatus enum to add PENDING_GRADE and updated documentation

    old_enum_doc = '''class TestStatus(Enum):
    """Status of a test for a participant."""'''

    new_enum_doc = '''class TestStatus(Enum):
    """Status of a test for a participant.

    A test is reported as **failed** only when the student attended it and a
    failing result has been recorded (attended=True, passed=False).

    Absences are treated as tests not taken - they become overdue after due date,
    but never show as failed. Tests registered or attended without pass/fail yet
    show "Pending grade" state regardless of due date status.
    """'''

    content = content.replace(old_enum_doc, new_enum_doc)

    # 2. Update enum values to include PENDING_GRADE and update REGISTERED_NOT_GRADED handling

    old_values = '''class TestStatus(Enum): ...
        NOT_YET_DUE = "not_yet_due"  # Grey - test not yet due
        OVERDUE = "overdue"  # Red - test is due but not taken
        REGISTERED_NOT_GRADED = "registered_not_graded"  # Registered, waiting for grade'''

    new_values = '''class TestStatus(Enum): ...
            NOT_YET_DUE = "not_yet_due"  # Grey - test not yet due (or unregistered and early)
            OVERDUE = "overdue"  # Red - past due, never registered or recorded absent without pass/fail
            PENDING_GRADE = "pending_grade"'''

    old_values_pattern = r'NOT_YET_DUE.*?test not yet due\s+\n\s+OVERDUE.*?\s+# test is due but not taken\n\s+REGISTERED_NOT_GRADED.*# Registered, waiting for grade'

    content_replacement = re.sub(old_values_pattern,
        '            NOT_YET_DUE = "not_yet_due"  # Grey - test not yet due (or unregistered and early)\n' +
        '            OVERDUE = "overdue"  # Red - past due, never registered or recorded absent without pass/fail\n' +
        '            PENDING_GRADE = "pending_grade"', content)

    print(f"After enum doc update...")

    # For now let's just output what we have so far and verify the file state

    with open(filepath, 'w') as f:
        f.write(content)

    print("Updates written to progress.py")


if __name__ == '__main__':
    main()
