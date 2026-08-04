

from pathlib import Path

prog_file = "/localscratch/tmpdir.111189/task-3/tmp/pacer-agent-sandbox-nivt09wv/pacer-fastapi/app/services/progress.py"  # type: ignore

with open(prog_file, "r") as f: content = f.read()
f.close()


# Helper method to get all course results (including failures) across user history - this should be added before _build_participant_info
helper_code_to_insert = '''\n    def _get_all_course_results(self, user_id: int):
        from app.models import CourseRun

            pass  # Placeholder for implementation


'''
