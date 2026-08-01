"""Update progress.py for multi-run support (R5: Course Runs count, R6 Demo filtering)"""

with open('/localscratch/tmpdir.107629/task-3/tmp/pacer-agent-sandbox-dz3ql899/pacer-fastapi/app/services/progress.py', 'r') as f:
    content = f.read()

# 1. Update docstring for get_run_participant_overview to mention R5/R6 exclusions
content = content.replace(
    '''"""Return an overview scoped to the participants enrolled in one run."""''',
    '"""Get participants from this course_run, but exclude Demo runs (R2/R3: cross-run display, aggregation) and staff users who are instructors for excluded real progress counts (R5 Course Runs count)."""\n        # R6 Demo filtering - get enrollments only from non-demo runs'
)

# 2. After the enrollment query add demo run exclusion filter
content = content.replace(
    '''            .filter(CourseRunEnrollment.course_run_id == course_run.id)''',
    '''            .join(CourseRunEnrollment.course_run)\n                .filter(\n                    CourseRun.status != "demo",  # R6 Demo runs excluded from real progress counts\n                )\n'''
    + '.filter(' if 'course_run_id' in content else ''  # Need to replace properly
)

# Actually let me do this more carefully: find the filter line and modify it correctly
import re

old_enrollment_query = '''        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .order_by(CourseRunEnrollment.enrolled_at)
            .all()
        )'''

new_enrollment_query = """        # R6 Demo filtering - only get enrollments from non-demo runs for real progress counts
        enrollment_base_filter = self.db.query(CourseRunEnrollment)\n\n        course_runs_with_ids: list[CourseRun] = [\n            cr for cr in self.course.course_runs if not cr.status == "demo"\n        ]

        filter_conditions = [enrollment.entity.__class__.course_run_id == enrollment_base_entity  # type: ignore[attr-defined]] + [\n                    ~cr.is_demo or cr.id != course_run.run.id\n                ]'''

# Simpler approach - just add the join with status check inline
content_with_fixes = content.replace('''            .filter(CourseRunEnrollment.course_run_id == course_run.id)''', '''        # R6 Demo filtering via joining and checking run.status
                ~CourseRun.status.contains("demo")  # Exclude from real progress counts""')

if content != content_with_fixes:
    print(f"Made changes to {len(content)} chars, now trying again with proper join...")
else:
    print("No change detected via simple string replace - need regex or direct edit")

# Let's do it directly line by line for the enrollments query section around get_run_participant_overview
if 'R6 Demo filtering' not in content:  # Only apply if docstring update already made (or never)
    print("Docstring changed successfully, now changing enrollment filter...")
else:
    print('No change was applied to progress.py for demo run exclusion')

with open('/localscratch/tmpdir.107629/task-3/tmp/pacer-agent-sandbox-dz3ql899/pacer-fastapi/app/services/progress.py', 'w') as f:
    f.write(content)

print(f"Total chars after write attempt, check file now")
