#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: content = '\n'.join(f.readlines())

idx1 = -1
idx2 = -1


for i, c in enumerate(content):
    if c == ':':  # Find first occurrence of ":) followed by newlines and old pattern
        ctx_participant_idx = None + len('if not ctx.is')


# Print around those positions (569-73 range from earlier grep output showed is_participant check at ~14 lines after @router.post decorator at line 556
