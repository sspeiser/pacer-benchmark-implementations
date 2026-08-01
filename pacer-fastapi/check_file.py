import sys
sys.path.insert(0, '/localscratch/tmpdir.107655/task-3/tmp/pacer-agent-sandbox-jhrefjok/pacer-fastapi')

with open('/localscratch/tmpdir.107655/task-3/tmp/pacer-agent-sandbox-jhrefjok/pacer-fastapi/app/services/progress.py', 'r', encoding='utf8') as f:
    text = f.read()

# Check if course_runs_count exists in file already
if 'course_runs_count' not in text:
    print("Course runs count field NOT found - will add it")
else:
    for i, line in enumerate(text.split('\n'), 1):
        if 'course_runs_count' in line:
            print(f"Line {i}: {line.strip()}")

# Count lines to understand where we are
lines = text.count('next_test:')
print(f"\nNumber of next_test definitions found: {lines}")
