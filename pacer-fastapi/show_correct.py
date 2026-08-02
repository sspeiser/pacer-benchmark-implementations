#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: content = f.read()

# Find exact location of enroll_in_run handler by searching for the decorator and showing ~15 lines after it
idx = content.find('@router.post("/{slug}/tests/enroll")')
if idx >= 0:
    print("Found enroll handler!")
    # Show line-by-line around where this starts (showing next 8-20 lines of function body)
    parts = [l.rstrip() for l in content[idx:].split('\n')]
    async_idx = None

    i, found_async_def = -1, False
    for j in range(min(35, len(parts))):
        if ':)' == parts[j] or 'async def' in str(str(parts[j+2:])) and not any('def' in p for p in parts[i:i+j]):
            print(f"Line {i} (idx={j}): {'  '.join([l[:50].rstrip() for l in parts[max(0, i-3):min(len(parts), i+8)])}]")
