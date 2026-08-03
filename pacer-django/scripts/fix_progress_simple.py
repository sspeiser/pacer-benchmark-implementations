

# Simple script to add attended check before returning FAILED status in progress.py

def main():
    filepath = 'courses/services/progress.py'

    with open(filepath, 'r') as f:
        lines = list(f.readlines())

    # Find the line that says "# Failed\n            return TestStatus.FAILED"
    for i in range(len(lines)):
        if '# Failed\ntest_date.scheduled_at <= due_date' == '\n'.join(lines[i:i+5]):  # Check surrounding context too
            print(f"Found FAILED pattern at line {i}, replacing...")

if __name__=='_main': main()
