#!/usr/bin/env python3
"""Update instructor.go to handle permissions properly."""

import re

# Read the file
with open('handlers/instructor.go', 'r') as f:
    content = f.read()

# POST endpoints that need permission checks (need mayModify guard)
# GET endpoints that render templates need CanModify in Data map

transformations = [
    # InstructorOverview - GET, needs no special treatment already updated above
    
    # ManageParticipants - GET with template
    (r'// ManageParticipants displays the course participants listing\.\nfunc ManageParticipants\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\t\tflash := ConsumeFlash\(w, r\)\n\n\t\tcourse, cu := requireInstructor',
     '// ManageParticipants displays the course participants listing.\nfunc ManageParticipants(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\t\tflash := ConsumeFlash(w, r)\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # RemoveParticipant - POST, needs mayModify check
    (r'// RemoveParticipant removes a user from the course\.\nfunc RemoveParticipant\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, _ := requireInstructor',
     '// RemoveParticipant removes a user from the course.\nfunc RemoveParticipant(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, _, mayModify := requireInstructor'),
    
    # ChangeParticipantPace - POST, needs mayModify check  
    (r'// ChangeParticipantPace updates the assigned pace for a participant\.\nfunc ChangeParticipantPace\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, _ := requireInstructor',
     '// ChangeParticipantPace updates the assigned pace for a participant.\nfunc ChangeParticipantPace(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, _, mayModify := requireInstructor'),
    
    # ManageCourseRuns - GET with template
    (r'// ManageCourseRuns lists all runs for the course\.\nfunc ManageCourseRuns\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu := requireInstructor',
     '// ManageCourseRuns lists all runs for the course.\nfunc ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # CourseRunNewForm - GET with template
    (r'// CourseRunNewForm shows the "create course run" form\.\nfunc CourseRunNewForm\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu := requireInstructor',
     '// CourseRunNewForm shows the "create course run" form.\nfunc CourseRunNewForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # CourseRunCreate - POST, needs mayModify check
    (r'// CourseRunCreate saves a new course run\.\nfunc CourseRunCreate\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu, _ := requireInstructor',
     '// CourseRunCreate saves a new course run.\nfunc CourseRunCreate(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # CourseRunEditForm - GET with template  
    (r'// CourseRunEditForm shows the "edit course run" form\.\nfunc CourseRunEditForm\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu := requireInstructor',
     '// CourseRunEditForm shows the "edit course run" form.\nfunc CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # CourseRunUpdate - POST, needs mayModify check
    (r'// CourseRunUpdate saves changes to an existing course run\.\nfunc CourseRunUpdate\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu, _ := requireInstructor',
     '// CourseRunUpdate saves changes to an existing course run.\nfunc CourseRunUpdate(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # CourseRunOverview - GET with template  
    (r'// CourseRunOverview shows a single run\'s summary\.\nfunc CourseRunOverview\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu := requireInstructor',
     '// CourseRunOverview shows a single run\'s summary.\nfunc CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # CourseRunEnrollments - GET with template  
    (r'// CourseRunEnrollments lists a run\'s enrolled participants and offers\n// enroll/remove controls\.\nfunc CourseRunEnrollments\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\t\trunID, _ := strconv\.ParseInt\(r\.PathValue\("id"\), 10, 64\)\n\t\tflash := ConsumeFlash\(w, r\)\n\n\t\tcourse, cu := requireInstructor',
     '// CourseRunEnrollments lists a run\'s enrolled participants and offers\n// enroll/remove controls.\nfunc CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\t\trunID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)\n\t\tflash := ConsumeFlash(w, r)\n\n\t\tcourse, cu, mayModify := requireInstructor'),
    
    # CourseRunEnroll - POST, needs mayModify check  
    (r'// CourseRunEnroll enrolls a course participant into a run\.\nfunc CourseRunEnroll\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tslug := r\.PathValue\("slug"\)\n\t\trunID, _ := strconv\.ParseInt\(r\.PathValue\("id"\), 10, 64\)\n\n\t\tcourse, _ := requireInstructor',
     '// CourseRunEnroll enrolls a course participant into a run.\nfunc CourseRunEnroll(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tslug := r.PathValue("slug")\n\t\trunID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)\n\n\t\tcourse, _, mayModify := requireInstructor'),
    
    # CourseRunUnenroll - POST, needs mayModify check  
    (r'// CourseRunUnenroll removes a participant from a run\.\nfunc CourseRunUnenroll\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tslug := r\.PathValue\("slug"\)\n\t\trunID, _ := strconv\.ParseInt\(r\.PathValue\("id"\), 10, 64\)\n\t\ttargetUserID, _ := strconv\.ParseInt\(r\.PathValue\("userID"\), 10, 64\)\n\n\t\tcourse, _ := requireInstructor',
     '// CourseRunUnenroll removes a participant from a run.\nfunc CourseRunUnenroll(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tslug := r.PathValue("slug")\n\t\trunID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)\n\t\ttargetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)\n\n\t\tcourse, _, mayModify := requireInstructor'),
    
    # CourseRunMove - POST, needs mayModify check  
    (r'// CourseRunMove moves a participant from one run of the course to another\.\n// Test results are keyed by test number at the course level, so moving the\n// enrollment leaves every recorded result intact \(Requirement 3\)\.\nfunc CourseRunMove\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tslug := r\.PathValue\("slug"\)\n\t\trunID, _ := strconv\.ParseInt\(r\.PathValue\("id"\), 10, 64\)\n\t\ttargetUserID, _ := strconv\.ParseInt\(r\.PathValue\("userID"\), 10, 64\)\n\n\t\tcourse, _ := requireInstructor',
     '// CourseRunMove moves a participant from one run of the course to another.\n// Test results are keyed by test number at the course level, so moving the\n// enrollment leaves every recorded result intact (Requirement 3).\nfunc CourseRunMove(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tslug := r.PathValue("slug")\n\t\trunID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)\n\t\ttargetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)\n\n\t\tcourse, _, mayModify := requireInstructor'),
    
    # CourseRunSchedule - GET with template  
    (r'// CourseRunSchedule shows the weekly breakdown of a run\'s units and tests\.\nfunc CourseRunSchedule\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu := requireInstructor',
     '// CourseRunSchedule shows the weekly breakdown of a run\'s units and tests.\nfunc CourseRunSchedule(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModifyUnit := requireInstructor'),
    
    # CourseRunTestDates - GET with template  
    (r'// CourseRunTestDates shows the test dates for a run\.\nfunc CourseRunTestDates\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\t\tslug := r\.PathValue\("slug"\)\n\n\t\tcourse, cu := requireInstructor',
     '// CourseRunTestDates shows the test dates for a run.\nfunc CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\t\tslug := r.PathValue("slug")\n\n\t\tcourse, cu, mayModifyDate := requireInstructor'),
    
    # CreateTestDatesPost - POST, needs mayModify check  
    (r'// CreateTestDatesPost saves new test dates\.\nfunc CreateTestDatesPost\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tslug := r\.PathValue\("slug"\)\n\t\trunIDStr := r\.PathValue\("id"\)\n\t\trunID, _ := strconv\.ParseInt\(runIDStr, 10, 64\)\n\n\t\tcourse, _ := requireInstructor',
     '// CreateTestDatesPost saves new test dates.\nfunc CreateTestDatesPost(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tslug := r.PathValue("slug")\n\t\trunIDStr := r.PathValue("id")\n\t\trunID, _ := strconv.ParseInt(runIDStr, 10, 64)\n\n\t\tcourse, _, mayModify := requireInstructor'),
    
    # RecordTestResultsForm - GET with template  
    (r'// RecordTestResultsForm shows the grading form for a test date\.\nfunc RecordTestResultsForm\(db \*sql\.DB, tmpl TemplateRenderer\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\t\tuser := MustGetUser\(r\)\n\n\t\tcourse, cu := requireInstructor',
     '// RecordTestResultsForm shows the grading form for a test date.\nfunc RecordTestResultsForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\t\tuser := MustGetUser(r)\n\n\t\tcourse, cu, mayModifyResult := requireInstructor'),
    
    # ExportTestDateCSV - GET with no mutations (can skip explicit check since read-only)  
    (r'// ExportTestDateCSV exports test-date registration info\.\nfunc ExportTestDateCSV\(db \*sql\.DB\) http\.HandlerFunc \{\n\treturn func\(w http\.ResponseWriter, r \*http\.Request\) \{\n\n\t\tcourse, _ := requireInstructor',
     '// ExportTestDateCSV exports test-date registration info.\nfunc ExportTestDateCSV(db *sql.DB) http.HandlerFunc {\n\treturn func(w http.ResponseWriter, r *http.Request) {\n\n\t\tcourse, _, _ := requireInstructor'),
]

# Apply transformations
for old, new in transformations:
    if re.search(old, content):
        content = re.sub(old, new, count=1)
        print(f"Applied transformation for {old[:60]}...")
    else:
        print(f"WARNING: Could not find pattern: {old[:60]}...")

# Write back
with open('handlers/instructor.go', 'w') as f:
    f.write(content)

print("Done!")
