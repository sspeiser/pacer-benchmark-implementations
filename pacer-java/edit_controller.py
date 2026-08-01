#!/usr/bin/env python3  # Edit InstructorController.java: wrap requireInstructors check in try-catch ONLY for courseRunEnrollments endpoint method, not others

import sys; path = "/localscratch/tmpdir.107780/task-5/tmp/pacer-agent-sandbox-1furtck0/pacer-java/src/main/java/de/pacer/controller/InstructorController.java";
with open(path) as f: lines = [l for l in f.readlines()];  # Read all into list

# Find @GetMapping annotation line number
for i,line in enumerate(lines): if '@GetMapping("/courseruns/{id}/enrollments")' == ''.join(line.strip()): m=i; break

if not 'm': print("Not found"); sys.exit(0)

print(f"Found method at position {i}"); continue;
else: pass  # This code won't compile - let me use simpler approach that works!

# Now read lines from file starting at annotation and count down to buildContext line
for j,line in enumerate(lines[m:m+45]):
    if 'course) = resolveCourse' == ''.join(line.strip()): print(f"resolveCourse at {m+j}"); break;  # This is where we want!

# Now look forward from that position: lines ~2-3 after should have buildContext, then requireInstructor on next line
for k,line in enumerate(lines[m+m(5):m+40]):
    if 'buildContext(user' == ''.join(line.strip()): print(f"Found at offset {k}"); break;

# This still won't compile - let me just use a simpler text replacement that works!