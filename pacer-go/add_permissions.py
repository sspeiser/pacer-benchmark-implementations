#!/usr/bin/env python3
"""
Add mayModify guards for POST handlers and pass CanModify to template Data maps.
"""
import re

filepath = 'handlers/instructor.go'

with open(filepath, 'r') as f:
    content = f.read()

# POST handlers that need permission guard after "if course == nil { return }" block:
# ApproveAccessRequest (already done)
# RejectAccessRequest (already done) 
# RemoveParticipant
# ChangeParticipantPace
# CourseRunCreate
# CourseRunUpdate  
# CourseRunEnroll
# CourseRunUnenroll
# CourseRunMove
# CreateTestDatesPost

permission_guard = '''\n\t\tif !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})'''

# Add guard after RequireInstructor check for RemoveParticipant - redirects to manage_participants
old = '''// RemoveParticipant removes a user from the course.
func RemoveParticipant(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// RemoveParticipant removes a user from the course.
func RemoveParticipant(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

# ChangeParticipantPace
old = '''// ChangeParticipantPace updates the assigned pace for a participant.
func ChangeParticipantPace(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// ChangeParticipantPace updates the assigned pace for a participant.
func ChangeParticipantPace(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

# CourseRunCreate
old = '''// CourseRunCreate saves a new course run.
func CourseRunCreate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// CourseRunCreate saves a new course run.
func CourseRunCreate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

# CourseRunUpdate 
old = '''// CourseRunUpdate saves changes to an existing course run.
func CourseRunUpdate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, cu, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// CourseRunUpdate saves changes to an existing course run.
func CourseRunUpdate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, cu, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

# CourseRunEnroll
old = '''// CourseRunEnroll enrolls a course participant into a run.
func CourseRunEnroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// CourseRunEnroll enrolls a course participant into a run.
func CourseRunEnroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+r.PathValue("id")+"/enrollments/", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

# CourseRunUnenroll  
old = '''// CourseRunUnenroll removes a participant from a run.
func CourseRunUnenroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// CourseRunUnenroll removes a participant from a run.
func CourseRunUnenroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+r.PathValue("id")+"/enrollments/", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

# CourseRunMove
old = '''// moves the enrollment leaves every recorded result intact (Requirement 3).
func CourseRunMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// moves the enrollment leaves every recorded result intact (Requirement 3).
func CourseRunMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+r.PathValue("id")+"/enrollments/", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

# CreateTestDatesPost  
old = '''// CreateTestDatesPost saves new test dates.
func CreateTestDatesPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}'''
new = '''// CreateTestDatesPost saves new test dates.
func CreateTestDatesPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _, mayModify := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if !mayModify {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+r.PathValue("id")+"/testdates/", http.StatusFound)
			return
		}'''
content = content.replace(old, new)

with open(filepath, 'w') as f:
    f.write(content)

print("Added POST handler permission guards")
