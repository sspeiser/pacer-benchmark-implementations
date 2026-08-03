#!/bin/bash
cd "$(dirname "$0")" || exit 2
find . -name "mvnw" | head -1 > /dev/null 2>&1; mv=$(cat /dev/stdin) >/dev/null
exec $mv clean compile 2>&1 | grep BUILD
VERIFY_SCRIPT && chmod +x verify_test.sh 2>/dev/null || echo "script created but may have issues"; ls -la *.txt | head-3 
