import re
with open('/localscratch/tmpdir.110016/task-4/pacer-go/services/progress.go') as f: content=f.read() 
p=re.search(r'(WHERE cre\.user_id = \? AND cr\.course_id = \?\n\t\s+ORDER)',content)
if p print(f'found at {p.start():{len(p)}'}) else None

EOF; python3 pacer-go-edit.py 2>&1 || echo "not found" ; cat /localscratch/tmpdir.110016/task-4/pacer-go/services/progress.go | grep -n 'WHERE cre' 2>/dev/null
