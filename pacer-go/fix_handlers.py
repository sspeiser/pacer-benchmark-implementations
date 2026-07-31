import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

replacements = [
    # InstructorDashboard
    (
        """			tmpl.Render(w, "courses/instructor_dashboard.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"ParticipantCount": participantCount,
					"RequestCount":     requestCount,
					"RunCount":         runCount,
				},
			})""",
        """			data := map[string]any{
				"ParticipantCount": participantCount,
				"RequestCount":     requestCount,
				"RunCount":         runCount,
			}
			populateInstructorData(db, course, user, data)

			tmpl.Render(w, "courses/instructor_dashboard.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data:       data,
			})"""
    ),
    # InstructorOverview
    (
        """			tmpl.Render(w, "courses/participant_overview.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Participants": participants,
				},
			})""",
        """			data := map[string]any{
				"Participants": participants,
			}
			populateInstructorData(db, course, user, data)

			tmpl.Render(w, "courses/participant_overview.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data:       data,
			})"""
    ),
    # ManageAccessRequests
    (
        """			tmpl.Render(w, "courses/manage_access_requests.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Requests": requests,
				},
			})""",
        """			data := map[string]any{
				"Requests": requests,
			}
			populateInstructorData(db, course, user, data)

			tmpl.Render(w, "courses/manage_access_requests.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data:       data,
			})"""
    ),
    # ManageParticipants
    (
        """			tmpl.Render(w, "courses/manage_participants.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Participants": participants,
				},
			})""",
        """			data := map[string]any{
				"Participants": participants,
			}
			populateInstructorData(db, course, user, data)

			tmpl.Render(w, "courses/manage_participants.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data:       data,
			})"""
    ),
    # ManageCourseRuns
    (
        """			tmpl.Render(w, "courses/manage_course_runs.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"CourseRuns":   runs,
					"StatusFilter": statusFilter,
					"Scope":        scope,
				},
			})""",
        """			data := map[string]any{
				"CourseRuns":   runs,
				"StatusFilter": statusFilter,
				"Scope":        scope,
			}
			populateInstructorData(db, course, user, data)

			tmpl.Render(w, "courses/manage_course_runs.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data:       data,
			})"""
    ),
    # CourseRunOverview
    (
        """			tmpl.Render(w, "courses/course_run_overview.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Run":          run,
					"Participants": participants,
				},
			})""",
        """			data := map[string]any{
				"Run":          run,
				"Participants": participants,
			}
			populateInstructorData(db, course, user, data)

			tmpl.Render(w, "courses/course_run_overview.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data:       data,
			})"""
    ),
    # CourseRunEnrollmentsGet
    (
        """			tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Run":        run,
					"Enrolled":   enrolled,
					"Candidates": candidates,
				},
			})""",
        """			data := map[string]any{
				"Run":        run,
				"Enrolled":   enrolled,
				"Candidates": candidates,
			}
			populateInstructorData(db, course, user, data)

			tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      flash,
				ActiveTab:  "instructor",
				Data:       data,
			})"""
    ),
]

for old, new in replacements:
    content = content.replace(old, new)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
