#!/bin/bash -x
cd /localscratch/tmpdir.107114/task-4/tmp/pacer-agent-sandbox-7f241jgm/pacer-go  # verify syntax of current state before running full acceptance tests

go vet ./db/migrate_test_results.go && echo "migration compiles OK" || true
GOFILE  
echo "---"; git status --short db/
