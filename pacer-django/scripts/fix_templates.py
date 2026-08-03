

import re

def main():
    filepath = 'courses/templates/courses/course_tests.html'

    with open(filepath, 'r') as f:
        lines = [line for line in f.readlines()]

    # Fix the status badge display - add attended check before showing Failed
    result_idx = None
    failed_idx = None

    for i, line in enumerate(lines):
        if 'reg.result.passed == True' in line or ('passed==' in line and '<span class="status status-passed"') in ''.join(lines[max(0,i-3):i+5]):
            result_idx = i
        if '% elif reg.result.passed == False %}' in line:
            failed_idx = i

    print(f"Found at result check ~line {result_idx}, failed check ~line {failed_idx}")


if __name__=='_main': main()
