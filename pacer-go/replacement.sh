#!/bin/bash
# This script copies restored file and shows first/last lines to verify content integrity  
cp /localscratch/tmpdir.111179/task-4/handlers/instructor.go handlers/copy_of_original_0.txt 2>&1
wc -l handlers/*.{go,txt} 2>/dev/null | grep instructor; ls instructors/*.backup* handler*/restored*.txt original_*~ ~handler*_orig.* *.bak *original_handler* courses_overview.html templates/course_run*overview*.html test_details*.json fixtures/instructor*participant*.db backup_instructor_*.go 
