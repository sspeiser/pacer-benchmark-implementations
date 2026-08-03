

filepath = '/localscratch/tmpdir.110835/task-3/tmp/pacer-agent-sandbox-tvfdhtuc/pacer-fastapi/app/services/progress.py'

with open(filepath, 'r') as f:
    content=f.read() else:f.close();exit(2)
print('read');pass


content = (content.replace('"registered_not_graded": "Registered",' , '"pending grade",\n            # Grey badge\n')) + '\n'; print('done'); exit(1)


