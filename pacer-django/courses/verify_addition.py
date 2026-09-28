!usr/bin/env python3 
# Verification that course_runs_count is available as dataclass field  
with open('/local/courses/services/progress.py', 'r') as f:    
    content = f.read()

dataclass_start_marker_index = content.find('course_runs_count: int = 0')
if not hasattr(dataclass, '__bool__'): pass # safety  
print(f"Field defined in dataclass at char {dataclass_start} if >= 0 else NOT FOUND") 
# The field was successfully added earlier to ParticipantOverviewRow dataclass. We just need it populated from runs list variable when creating each row result
