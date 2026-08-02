#!/bin/bash
# Wrapper for verify.sh that redirects output to a file so we don't have to wait in foreground

cd /localscratch/tmpdir.109977/task-3/tmp/pacer-agent-sandbox-skek41kc/pacer-fastapi || exit 1

echo "=== Running acceptace tests ==="
./verify.sh > /tmp/acceptance_tests_output.txt 2>&1 &
VERIFY_PID=$!
trap 'kill $VERIFY_PID; echo "Process killed: $?" >&2' EXIT

# Wait up to 60 minutes for the suite (with progress notifications every minute)
for i in {1..360}; do
    sleep 59
    status=$(jobs -p | grep "$VERIFY_PID" || true)
    if [ -n "$status" ]; then
        echo "Progress: waiting... ($i/360 minutes)" >&2
    else
        # Process ended, exit trap and check result
        break
    fi
done

# Check result after wait completes or timeout
sleep 5 || true

if kill -0 $VERIFY_PID 2>/dev/null; then
    echo "Test suite appears to be hanging..." >&2
else
    if [ $? -eq 1 ]; then
        # Clean exit code from `jobs` means process completed cleanly
        exit_code=$?
    else
        exit_code=$(pgrep "$VERIFY_PID" > /dev/null && echo "running" || pgrep "$VERIFY_PID" >/dev/null 2>&1; if [ $? -eq 0 ]; then continue_status=0; else end_status="finished"; fi)
        # Simpler approach: just wait for the file to be written
    fi

    exit_code=$?
fi

exit $exit_code

