#!/usr/bin/env python3

progress_content = open('/localscratch/tmpdir.111189/task-3/tmp/pacer-agent-sandbox-nivt09wv/pacer-fastapi/app/services/progress.py').read()


marker = '        return result\n\n    def _build_participant_info'
new_text = '''        return result

    def _get_all_registrations(self, user_id: int):
        """Get all test registrations for a user in this course history. Only includes non-demo."""''' + '\n\n'

