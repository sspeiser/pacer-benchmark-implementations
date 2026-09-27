#!/usr/bin/env python3
"""Add CanModify and AllowModifyFlag to template Data maps."""
import re

filepath = 'handlers/instructor.go'

with open(filepath, 'r') as f:
    content = f.read()

# Fix ManageParticipants - add CanModify and AllowModifyFlag
old = '''tmpl.Render(w, "courses/manage_participants.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Participants": participants,
			},
		})
	}'''
new = '''tmpl.Render(w, "courses/manage_participants.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Participants":    participants,
				"AllowModifyFlag": mayModify,
			},
		})
	}'''
content = content.replace(old, new)

# Fix ManageCourseRuns - add CanModify
old = '''tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"StatusFilter": statusFilter,
				"Scope":        scope,
				"CourseRuns":   courseRuns,
			},
		})'''
new = '''tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"StatusFilter":    statusFilter,
				"Scope":           scope,
				"CourseRuns":      courseRuns,
				"AllowModifyFlag": mayModify,
			},
		})'''
content = content.replace(old, new)

# Fix CourseRunNewForm - add CanModify
old = '''tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          run,
				"Heading":      "Create course run",
				"Action":       "/courses/" + slug + "/instructor/courseruns/new/",
				"Instructors":  instructors,
				"StudyPrograms": studyPrograms,
				"CourseLevels": courseLevels,
			},
		})'''
new = '''tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":             run,
				"Heading":         "Create course run",
				"Action":          "/courses/" + slug + "/instructor/courseruns/new/",
				"Instructors":     instructors,
				"StudyPrograms":   studyPrograms,
				"CourseLevels":    courseLevels,
				"AllowModifyFlag": mayModify,
			},
		})'''
content = content.replace(old, new)

# Fix CourseRunEditForm - add CanModify
old = '''tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":             run,
				"Heading":         "Edit course run",
				"Action":          "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/edit/",
				"Instructors":     instructors,
				"StudyPrograms":   studyPrograms,
				"CourseLevels":    courseLevels,
			},
		})'''
new = '''tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":             run,
				"Heading":         "Edit course run",
				"Action":          "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/edit/",
				"Instructors":     instructors,
				"StudyPrograms":   studyPrograms,
				"CourseLevels":    courseLevels,
				"AllowModifyFlag": mayModify,
			},
		})'''
content = content.replace(old, new)

# Fix CourseRunOverview - add CanModify
old = '''tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":                 run,
				"InstructorName":      instructorName,
				"Participants":        participants,
				"ParticipantCount":    participantCount,
				"UnitsWithStatus":     units,
				"Tests":               tests,
				"AvgUnitPercentage":   avgUnitPct,
				"BestUnitPercentage":  bestUnitPct,
				"WorstUnitPercentage": worstUnitPct,
			},
		})'''
new = '''tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":                 run,
				"InstructorName":      instructorName,
				"Participants":        participants,
				"ParticipantCount":    participantCount,
				"UnitsWithStatus":     units,
				"Tests":               tests,
				"AvgUnitPercentage":   avgUnitPct,
				"BestUnitPercentage":  bestUnitPct,
				"WorstUnitPercentage": worstUnitPct,
				"AllowModifyFlag":    mayModify,
			},
		})'''
content = content.replace(old, new)

# Fix CourseRunEnrollments - add CanModify  
old = '''tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":             run,
				"InstructorName":  instructorName,
				"Enrollments":     enrollments,
				"MoveTargets":     moveTargets,
				"UnitPctData":     unitPctData,
			},
		})'''
new = '''tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":             run,
				"InstructorName":  instructorName,
				"Enrollments":     enrollments,
				"MoveTargets":     moveTargets,
				"UnitPctData":     unitPctData,
				"AllowModifyFlag": mayModify,
			},
		})'''
content = content.replace(old, new)

# Fix CourseRunSchedule - add CanModify (uses mayModifyUnit name)  
old = '''tmpl.Render(w, "courses/course_run_schedule.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"WeeklyRows":     rows,
			},
		})'''
new = '''tmpl.Render(w, "courses/course_run_schedule.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"WeeklyRows":     rows,
				"AllowModifyFlag": mayModifyUnit,
			},
		})'''
content = content.replace(old, new)

# Fix CourseRunTestDates - add CanModify (uses mayModifyDate name)
old = '''tmpl.Render(w, "courses/course_run_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"TestDates":      testDates,
				"WeeklyRows":     rows,
			},
		})'''
new = '''tmpl.Render(w, "courses/course_run_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"TestDates":      testDates,
				"WeeklyRows":     rows,
				"AllowModifyFlag": mayModifyDate,
			},
		})'''
content = content.replace(old, new)

# Fix RecordTestResultsForm - add CanModify (uses mayModifyResult name)  
old = '''tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"TestDate":       testDateID,
				"Enrollees":      enrollees,
			},
		})'''
new = '''tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"TestDate":       testDateID,
				"Enrollees":      enrollees,
				"AllowModifyFlag": mayModifyResult,
			},
		})'''
content = content.replace(old, new)

with open(filepath, 'w') as f:
    f.write(content)

print("Added AllowModifyFlag to template renderers")
