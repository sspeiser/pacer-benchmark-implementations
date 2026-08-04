

"""Test that Write tool works for file operations without shell quoting issues."""

with open("/localscratch/tmpdir.111189/task-3/tmp/pacer-agent-sandbox-nivt09wv/pacer-fastapi/app/services/test_write.py", "r") as f:
    content = f.read()


print(f"File has {len(content)} chars and was created successfully via Write tool without heredoc nesting problems!")
