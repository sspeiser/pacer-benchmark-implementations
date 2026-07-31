import re

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

def replace_render(name, data_map_fields):
    # This regex looks for the tmpl.Render call for a specific template
    # and captures the PageData struct.
    # It's tricky because of nested braces.
    
    # Instead, let's look for:
    # tmpl.Render(w, "template_name", PageData { ... })
    
    pattern = rf"tmpl\.Render\(w, \"{name}\", PageData\s*\{{([\s\S]*?)\}}"
    
    def subst(match):
        body = match.group(1)
        # We need to extract the 'Data' field from the body
        # and move it before the render call.
        
        # Find where Data: map[string]any{ ... } is
        data_pattern = r"Data:\s*map\[string\]any\s*\{([\s\S]*?)\},"
        data_match = re.search(data_pattern, body)
        if not data_match:
            return match.group(0) # No change if no Data map found
        
        data_content = data_match.group(1).strip()
        # Construct the new version
        # We need to figure out what the local variables for those fields are.
        # This is hard because the regex doesn't know the context.
        return match.group(0) # Fallback

    return re.sub(pattern, subst, content)

# Let's just do a series of simple string replacements using exact matches from cat -A
# but since I can't easily use tabs in python strings without \t, I'll use them.

replacements = [
    (
        "\t\ttmpl.Render(w, \"courses/instructor_dashboard.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData: map[string]any{\n"
        "\t\t\t\t\"ParticipantCount\": participantCount,\n"
        "\t\t\t\t\"RequestCount\":     requestCount,\n"
        "\t\t\t\t\"RunCount\":         runCount,\n"
        "\t\t\t},\n"
        "\t\t})",
        "\t\tdata := map[string]any{\n"
        "\t\t\t\"ParticipantCount\": participantCount,\n"
        "\t\t\t\"RequestCount\":     requestCount,\n"
        "\t\t\t\"RunCount\":         runCount,\n"
        "\t\t}\n"
        "\t\tpopulateInstructorData(db, course, user, data)\n\n"
        "\t\ttmpl.Render(w, \"courses/instructor_dashboard.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData:       data,\n"
        "\t\t})"
    ),
    (
        "\t\ttmpl.Render(w, \"courses/participant_overview.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData: map[string]any{\n"
        "\t\t\t\t\"Participants\": participants,\n"
        "\t\t\t},\n"
        "\t\t})",
        "\t\tdata := map[string]any{\n"
        "\t\t\t\"Participants\": participants,\n"
        "\t\t}\n"
        "\t\tpopulateInstructorData(db, course, user, data)\n\n"
        "\t\ttmpl.Render(w, \"courses/participant_overview.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData:       data,\n"
        "\t\t})"
    ),
    (
        "\t\ttmpl.Render(w, \"courses/manage_access_requests.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData: map[string]any{\n"
        "\t\t\t\t\"Requests\": requests,\n"
        "\t\t\t},\n"
        "\t\t})",
        "\t\tdata := map[string]any{\n"
        "\t\t\t\"Requests\": requests,\n"
        "\t\t}\n"
        "\t\tpopulateInstructorData(db, course, user, data)\n\n"
        "\t\ttmpl.Render(w, \"courses/manage_access_requests.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData:       data,\n"
        "\t\t})"
    ),
    (
        "\t\ttmpl.Render(w, \"courses/manage_participants.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData: map[string]any{\n"
        "\t\t\t\t\"Participants\": participants,\n"
        "\t\t\t},\n"
        "\t\t})",
        "\t\tdata := map[string]any{\n"
        "\t\t\t\"Participants\": participants,\n"
        "\t\t}\n"
        "\t\tpopulateInstructorData(db, course, user, data)\n\n"
        "\t\ttmpl.Render(w, \"courses/manage_participants.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData:       data,\n"
        "\t\t})"
    ),
    (
        "\t\ttmpl.Render(w, \"courses/manage_course_runs.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData: map[string]any{\n"
        "\t\t\t\t\"CourseRuns\":   runs,\n"
        "\t\t\t\t\"StatusFilter\": statusFilter,\n"
        "\t\t\t\t\"Scope\":        scope,\n"
        "\t\t\t},\n"
        "\t\t})",
        "\t\tdata := map[string]any{\n"
        "\t\t\t\"CourseRuns\":   runs,\n"
        "\t\t\t\"StatusFilter\": statusFilter,\n"
        "\t\t\t\"Scope\":        scope,\n"
        "\t\t}\n"
        "\t\tpopulateInstructorData(db, course, user, data)\n\n"
        "\t\ttmpl.Render(w, \"courses/manage_course_runs.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData:       data,\n"
        "\t\t})"
    ),
    (
        "\t\ttmpl.Render(w, \"courses/course_run_overview.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData: map[string]any{\n"
        "\t\t\t\t\"Run\":          run,\n"
        "\t\t\t\t\"Participants\": participants,\n"
        "\t\t\t},\n"
        "\t\t})",
        "\t\tdata := map[string]any{\n"
        "\t\t\t\"Run\":          run,\n"
        "\t\t\t\"Participants\": participants,\n"
        "\t\t}\n"
        "\t\tpopulateInstructorData(db, course, user, data)\n\n"
        "\t\ttmpl.Render(w, \"courses/course_run_overview.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData:       data,\n"
        "\t\t})"
    ),
    (
        "\t\ttmpl.Render(w, \"courses/course_run_enrollments.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData: map[string]any{\n"
        "\t\t\t\t\"Run\":        run,\n"
        "\t\t\t\t\"Enrolled\":   enrolled,\n"
        "\t\t\t\t\"Candidates\": candidates,\n"
        "\t\t\t},\n"
        "\t\t})",
        "\t\tdata := map[string]any{\n"
        "\t\t\t\"Run\":        run,\n"
        "\t\t\t\"Enrolled\":   enrolled,\n"
        "\t\t\t\"Candidates\": candidates,\n"
        "\t\t}\n"
        "\t\tpopulateInstructorData(db, course, user, data)\n\n"
        "\t\ttmpl.Render(w, \"courses/course_run_enrollments.html\", PageData{\n"
        "\t\t\tUser:       user,\n"
        "\t\t\tCourse:     course,\n"
        "\t\t\tCourseUser: cu,\n"
        "\t\t\tFlash:      flash,\n"
        "\t\t\tActiveTab:  \"instructor\",\n"
        "\t\t\tData:       data,\n"
        "\t\t})"
    ),
]

for old, new in replacements:
    content = content.replace(old, new)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
