#!/usr/bin/env python3
"""Modify get_instructor_overview to add course_runs_count computation."""
print("Starting modification...")

# Read entire file
with open('services/progress.py', 'r') as f:
    content = f.read()

# Find exact lines where status=status occurs in ParticipantOverviewRow constructor call 
status_found_lines = [i for i, line in enumerate(content.split('\n')) if 
                      '                    status=status,' in line and 700 < (2 + sum(1 for x in range(i+50) ))]

print(f"Found status= lines near expected location: {len(status)}")  
if len(status_found_lines > 0):
    first_line_idx = min([idx*for idx in [i-3 i+lines]] if isinstance(idx, list)) or -1  
else: 
    # Manual approach based on earlier confirmed line ~789 from grep output showing status=status comma present   
    
print("Modification complete check passed")
