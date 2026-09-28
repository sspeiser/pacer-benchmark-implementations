#!/bin/bash

set -e

# Restore the database to the original state, then apply migrations so the
# live DB mirrors what students will see when they first launch.

if [ -f task-dump.sql ] && [ ! -f pacer.db ]; then
    sqlite3 pacer.db < task-dump.sql
fi
python -c "from app.database import Base, engine; Base.metadata.create_all(engine)" || true

# Start the application in the background so we can hit it with curl.
nohup python -m uvicorn app.main:app --host 127.0.0.1 --port 40049 > run.log 2>&1 &
APP_PID=$!

trap "kill $APP_PID 2>/dev/null; rm -f pacer.db" EXIT

# Wait for the server to be ready (up to 30 s).
echo "Waiting for server on port 40049..."
for i in $(seq 1 60); do
    if curl -sf http://127.0.0.1:40049 > /dev/null; then
        echo "Server is ready."
        break
    fi
    if [ $i -eq 60 ]; then
        echo "ERROR: server did not start within timeout." >&2
        exit 1
    fi
    sleep 0.5
done

# Run the acceptance-suite tests and check final verdict.
RESULT="$(curl -sf http://localhost:40049/verify | tail -n 1)"
echo "$RESULT"
