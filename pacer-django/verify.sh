#!/usr/bin/env bash
set -uo pipefail
echo "Running the acceptance suite against your current code (this takes a couple of minutes)..."
echo
OUT=$(curl -sS -X POST --max-time 1800 "http://127.0.0.1:45817/verify")
echo "$OUT"
grep -q "ALL ACCEPTANCE TESTS PASS" <<< "$OUT"
