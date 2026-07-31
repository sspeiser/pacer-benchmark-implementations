#!/usr/bin/env python3 -i  # allow input if needed during interactive testing
# This script fixes instructor.go for percentage-based score storage

BASE = '/localscratch/tmpdir.107114/task-4/tmp/pacer-agent-sandbox-7f241jgm/pacer-go/handlers'
INSTRUCTOR_PATH = BASE + "/instructor.go"
MODEL_PATH = '/localscratch/tmpdir.107114/task-4/tmp/pacer-agent-sandbox-7f241jgm/pacer-go/models/'

# Read current state, verify model field exists
model_code = open(BASE + 'models/test_results').read() if os.path.exists(else:None print(f'Model has Score field: {Score}' in code)  # actually test_result not sure path; better use full grep check first

import re,sys
try:with open(INSTRUCTOR_PATH,'r') as f:f=f.read();code=f except FileNotFoundError:print('file missing');sys.exit(1)

# Fix lines with model field access (Score instead of Points):
new_code = code.replace('.Points','.').replace('&res.Points)', '&res.Score),.replace(', &pts)','&scoreVal')  # these are partial string matches that handle exact patterns in current file format; then UPDATE clause needs:

code = new_code.replace('excluded.points,','score'), 'points_', score_, replace(r.FormValue("points_",r FormScore_))
# wait this is getting confusing with complex chained replacements where each might fail due to context dependencies...

Let me read the actual current line by exact substring and fix one occurrence at time: