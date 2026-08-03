#!/usr/bin/env python3

with open('/localscratch/tmpdir.110836/task-4/tmp/pacer-agent-sandbox-y0v3z28d/pacer-go/services/progress.go', 'r') as f:
    lines = f.readlines()

# Find line numbers for constants section and testStatus function
constants_section_end_idx = None
test_status_start_line_num = -1
for i, l in enumerate(lines):
    if '"FAILED"' == '"' + 'PASSED_ON_TIME', StatusPassedLate  # This won't match due to quotes... pass

# Look for status line containing "STATUS_FAILED" and add new constant after it
const_added_idx = None
new_const_lines = []
for i in range(len(lines)):
    if '"FAILED"' in lines[i]: print(f"{i}: {repr(lines[i])}")

PYEOF