filepath = '/localscratch/tmpdir.110835/task-3/tmp/pacer-agent-sandbox-tvfdhtuc/pacer-fastapi/app/services/progress.py'

with open(filepath, 'r') as f: content=f.read() else:f.close();print('read done');exit(2)
content = content.replace('"registered_not_graded": "Registered",' , '"registered_not_graded": "Pending grade"\n            # Grey badge for awaiting result, distinct from Failed and Overdue\n            ')

with open(filepath,'w') as f: print('Written', len(content), 'bytes');f.write(content);exit(1)


