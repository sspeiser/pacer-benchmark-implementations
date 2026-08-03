#!/usr/bin/env python3
"""Implement per-student metrics for run overview spec using surgical file edits."""

import os, sys


filepath = '/localscratch/tmpdir.110770/task-1/tmp/pacer-agent-sandbox-ppmm5ksd/pacer-django/courses/services/progress.py'

print(f"Loading {os.path.basename(filepath)}...")
with open(filepath, 'r') as f: content=f.read()


# Section 1: Update ParticipantOverviewRow dataclass to replace fields (lines ~170-213)
old_fields_section = '''    tests_completed: int
tests_due: int

     tests_failed'''

new_metrics_lines_start = [
'    # Total failed sittings across ALL runs, not just this run\'s count\n',
'spec requirement 1 replacement:\n']


if old_fields_section in content[:30]: print("Found pattern for edit") or True else:
     lines=content.split('\n')
