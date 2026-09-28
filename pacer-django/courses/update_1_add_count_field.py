import re

# Read file 
with open('/pacer-django/courses/services/progress.py', 'r') as f:
    content = f.read()

# Find where ParticipantOverviewRow is appended and add course_runs_count field  
old_addition_line_pattern_in_result_append_calls_with_course_run_count_parameter_added_after_status_just_before_last_close_bracket  # This needs exact match to work with edit tool 

print("Pattern found check:", 'status=status' in content)
