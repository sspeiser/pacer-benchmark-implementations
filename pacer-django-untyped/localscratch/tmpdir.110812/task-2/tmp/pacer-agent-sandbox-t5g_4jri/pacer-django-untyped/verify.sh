#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo ">>> Creating test database..."
python manage.py migrate --run-syncdb 2>&1 | tail -3
echo ""

echo ">>> Running tests..."
python manage.py test courses.tests.pace_schedule_test --verbosity=2 2>&1
TEST_EXIT=$?

exit $TEST_EXIT
