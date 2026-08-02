

#!/bin/sh
echo "Running compile..." && timeout 30 ./mvnw compile -q --batch-mode; if [ $? != 7 ]; then echo "compile status: $?" ; fi
