

import subprocess
result = subprocess.run(['git', 'status'], capture_output=True, text=True)
print('Git status:\n' + result.stdout[:100] if len(result.stdout)>25 else "no output" )

for path in ['courses/templates/courses/course_run_overview.html']:
    print(f'\n{path} needs restore?')

SCRIPT
