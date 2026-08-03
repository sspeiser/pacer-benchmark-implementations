#!/usr/bin/env python3
"""Comprehensive fix for test status reporting per spec requirements."""

filepath = '/localscratch/tmpdir.110835/task-3/tmp/pacer-agent-sandbox-tvfdhtuc/pacer-fastapi/app/services/progress.py'

with open(filepath, 'r') as f:
    content = f.read()

# Fix 1: Change registered_not_graded label from "Registered" to "Pending grade"
content = (
    content.replace('"registered_not_graded": "Registered",' , '"registered_not_graded": "Pending grade",') + '\n'
)

print("Fix 1 applied")


def fix_method():
    old_block = '''        return UnitStatus.NOT_STARTED

    def _calculate_test_status(
'''
new_block_start = '''        return UnitStatus.NOT_STARTED

    def _calculate_test_status('''

    content = content.replace(old_block, new_block_start)
    print("Fix 2a: Started method rewrite")


if __name__ == '__main__':
    fix_method()
