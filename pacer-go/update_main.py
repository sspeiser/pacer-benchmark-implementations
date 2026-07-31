import sys

with open('main.go', 'r') as f:
    lines = f.readlines()

# 1. Add the route handler
insert_idx = -1
for i, line in enumerate(lines):
    if "mux.HandleFunc(\"POST /courses/{slug}/instructor/courseruns/{id}/enrollments/{userID}/remove/{" in line:
        insert_idx = i + 1
        break

if insert_idx != -1:
    lines.insert(insert_idx, '		mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/enrollments/{userID}/move/", handlers.CourseRunMove(database))\n')

# 2. Add to slashTerminatedRoutes
slash_routes_start = -1
for i, line in enumerate(lines):
    if "var slashTerminatedRoutes = []*regexp.Regexp{" in line:
        slash_routes_start = i
        break

if slash_routes_start != -1:
    # Find the end of the slice
    end_idx = -1
    for i in range(slash_routes_start + 1, len(lines)):
        if "}" in lines[i] and not any(x in lines[i] for x in ["regexp.MustCompile"]):
            end_idx = i
            break
    
    if end_idx != -1:
        # Insert before the closing brace
        lines.insert(end_idx, '		regexp.MustCompile(`^POST /courses/[^/]+/instructor/courseruns/[^/]+/enrollments/[^/]+/move/$`),\n')

with open('main.go', 'w') as f:
    f.writelines(lines)
