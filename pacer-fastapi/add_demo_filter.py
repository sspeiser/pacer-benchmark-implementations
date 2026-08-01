# Script to add demo run filtering for R6 requirement (R2/R3 use existing logic)

with open('/localscratch/tmpdir.107629/task-3/tmp/pacer-agent-sandbox-dz3ql899/pacer-fastapi/app/services/progress.py', 'r') as f:
    content = f.read()

# Add Demo filter - add after CourseRunEnrollment.course_run_id line
old_filter = '''            .filter(CourseRunEnrollment.course_run_id == course_run.id)'''
new_filter = """            .filter(
                CourseRunEnrollment.course_run_id == course_run.id,
                ~CourseRun.status.contains("demo"),  # R6: Demo runs excluded from real progress"""

content = content.replace(old_filter, new_filter.strip())

# Update docstring for get_run_participant_overview
old_doc = '''Return an overview scoped to the participants enrolled in one run."""'''
new_doc = 'Return an overview of participants. Excludes demo enrollments (R6)."'

content = content.replace(old_doc, new_doc)

with open('/localscratch/tmpdir.107629/task-3/tmp/pacer-agent-sandbox-dz3ql899/pacer-fastapi/app/services/progress.py', 'w') as f:
    f.write(content)

print("Done")
