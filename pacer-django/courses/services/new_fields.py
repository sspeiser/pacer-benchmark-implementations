with open('/localscratch/tmpdir.111176/task-1/tmp/pacer-agent-sandbox-74d7mivr/pacer-django/courses/services/progress.py', 'r') as f:
    lines = [l for l in f.readlines()]

new_fields_text = """\n        return round(self.tests_completed / self.units_due * 100)\n\n    # New columns for run overview (whole history metrics)\n    total_failures: int  # Total failed sittings across all tests in entire course history\n    open_failures: int | None = None  # Failed count on next test only; None if no next test exists\n    days_since_last_attended: int | None = None  # Whole days since most recent attended result (not just registered)\n    has_registered_ahead: bool = False  # True if any registration scheduled for future date"""

marker_text = """\n        return round(self.tests_completed / self.units_due * 100)""".split('\r')[-2] + '\n'
print(f"Looking for marker")
for i, line in enumerate(lines):
    print(f"{i}: {repr(line[:80])}")
