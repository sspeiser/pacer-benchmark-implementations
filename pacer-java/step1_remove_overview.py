import re

with open('src/main/resources/templates/base.html', 'r') as f: content = f.read()

# Remove the Overview entry (lines ~60-64 - it spans multiple lines)
old_entry = '''            <a th:href="@{/courses/{slug}/instructor/overview(slug=${course.slug})}"
               th:classappend="${activePage == 'instructor-overview'} ? '' :''">Overview</a>'''

content = content.replace(old_entry, '')  # Remove course-wide overview entry only
print("Removed Overview entry")

with open('src/main/resources/templates/base.html', 'w') as f:
    f.write(content)
