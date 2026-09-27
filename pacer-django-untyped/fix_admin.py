# Fix admin reference to points -> score
content = open('courses/admin.py').read()
old = "list_display = ('get_user', 'get_test', 'attended', 'points', 'passed'"
new = "list_display = ('get_user', 'get_test', 'attended', 'score', 'passed'"
if old in content:
    print(f"Replacing points with score")
    content = content.replace(old, new)
    open('courses/admin.py', 'w').write(content)
else:
    print("Pattern not found!")

# Run makemigrations dry run  
import os
os.system('python manage.py makemigrations courses --dry-run 2>&1 | head -30')
