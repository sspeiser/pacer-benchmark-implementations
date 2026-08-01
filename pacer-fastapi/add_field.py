import sys

path = '/localscratch/tmpdir.107655/task-3/tmp/pacer-agent-sandbox-jhrefjok/pacer-fastapi/app/services/progress.py'

with open(path, 'r', encoding='utf8') as f:
    lines = f.readlines()

# Find the line with next_test in ParticipantInfo class and add course_runs_count after it
output_lines = []
skip_nextline = False
for i, line in enumerate(lines):
    # Skip any continuation lines if we inserted our field - marker approach
    if skip_nextline:
        output_lines.append('\n')  # insert blank line before ProgressCalculator
        print(f"Inserted course_runs_count after next_test (at original pos {i+1})")
        break

    # Look for the ParticipantInfo class's second-to-last field definition
    stripped = line.strip()

    if 'next_unit: str =' in stripped and '@dataclass' not in ''.join(lines[max(0, i-5): min(len(lines),i+2)]):
        output_lines.append(line)  # append the current next_test line
        skip_nextline = True

    else:
        output_lines.append(line)

# After loop check if we skipped or need to handle differently
if not any('course_runs_count' in l for l in ''.join(output_lines + ['']).split('\n')[:50]):
    # Insert at end of ParticipantInfo class before ProgressCalculator
    found_cal_class = 'class ProgressCalculator:' in lines[139]  # line ~42 is next_test based on original file

print(f"Total output lines so far: {len(output_lines)}")

# Write back if changes were made
if len(lines) != len(output_lines):
    with open(path, 'w', encoding='utf8') as f:
        f.writelines(output_lines)

print("File written successfully", file=sys.stderr)
