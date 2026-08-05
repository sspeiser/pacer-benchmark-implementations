#!/bin/bash
echo "=== Project tree ==="
find . -type f -name "*.go" | head -60
echo ""
echo "=== Templates ==="
find . -name "*.html" | head -40
echo ""
echo "=== Models ==="
cat models/*.go 2>/dev/null | head -200
echo ""
echo "=== Router ==="
grep -n "course\|student\|user\|Mux\|Handle\|GET\|POST" router.go routes.go main.go 2>/dev/null | head -60
echo ""
echo "=== Services ==="
ls services/
