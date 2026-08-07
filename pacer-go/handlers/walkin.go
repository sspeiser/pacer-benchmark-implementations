package handlers

import (
	"database/sql"
	"fmt"
	"net/http"
	"strconv"

	"pacer/models"
)

func loadWalkinParticipants(db *sql.DB, courseID int64) []walkinParticipant {
	rows, err := db.Query(`SELECT cu.user_id, u.username FROM course_users cu
		JOIN users u ON u.id = cu.user_id WHERE cu.course_id = ? AND cu.is_participant = 1
		ORDER BY u.username ASC`, courseID)
	if err != nil {
		return []walkinParticipant{}
	}
	defer rows.Close()
	var result []walkinParticipant
	for rows.Next() {
		var wp walkinParticipant
		rows.Scan(&wp.UserID, &wp.Username)
		result = append(result, wp)
	}
	return result
}

func getCourseTests(db *sql.DB, courseID int64) []walkinTest {
	rows, err := db.Query(`SELECT id, title FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return []walkinTest{}
	}
	defer rows.Close()
	var result []walkinTest
	for rows.Next() {
		var wt walkinTest
		rows.Scan(&wt.ID, &wt.Title)
		result = append(result, wt)
	}
	return result
}

func findNextNotPassedTest(db *sql.DB, courseID, userID int64) (int64, error) {
	rows, err := db.Query(`SELECT t.id FROM tests t WHERE t.course_id = ? ORDER BY t.running_number ASC`, courseID)
	if err != nil || rows == nil {
		return 0, err
	}
	defer rows.Close()
	var testIDs []int64
	for rows.Next() {
		var tid int64
		rows.Scan(&tid)
		testIDs = append(testIDs, tid)
	}
	rows.Close()

	for _, testID := range testIDs {
		var count sql.NullInt64
		err := db.QueryRow(`SELECT COUNT(*) FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			WHERE tr.user_id = ? AND tr.test_id = ? AND res.attended = 1 AND COALESCE(res.passed, 0) = 1`,
			userID, testID).Scan(&count)
		if err != nil {
			continue
		}
		if !count.Valid || count.Int64 == 0 {
			return testID, nil
		}
	}
	return 0, nil
}

type walkinParticipant struct {
	UserID   int64
	Username string
}

type walkinTest struct {
	ID    int64
	Title string
}

func AddWalkIn(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		targetUserID, _ := strconv.ParseInt(r.FormValue("user_id"), 10, 64)
		if targetUserID == 0 {
			SetFlash(w, FlashMessage{Type: "info", Message: "Please select a participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var targetTestID int64
		if tidStr := r.FormValue("test_id"); tidStr != "" {
			var err2 error
			targetTestID, err2 = strconv.ParseInt(tidStr, 10, 64)
			if err2 != nil || targetTestID == 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selection."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
				return
			}
		}

		if targetTestID == 0 {
			var err error
			targetTestID, err = findNextNotPassedTest(db, course.ID, targetUserID)
			if err != nil || targetTestID == 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not determine default test. Please select one."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
				return
			}
		}

		var testCourseID int64
		if err := db.QueryRow(`SELECT course_id FROM tests WHERE id = ?`, targetTestID).Scan(&testCourseID); err != nil || testCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selection."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var username string
		if err := db.QueryRow(`SELECT u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.user_id = ? AND cu.course_id = ?`, targetUserID, course.ID).Scan(&username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var duplicate int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`, targetUserID, targetTestID, testDateID).Scan(&duplicate)
		if duplicate > 0 {
			var testTitle string
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, targetTestID).Scan(&testTitle)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		if _, err := db.Exec(`INSERT INTO test_registrations (user_id, test_id, test_date_id, registered_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP)`, targetUserID, targetTestID, testDateID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create registration."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var testTitle string
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, targetTestID).Scan(&testTitle)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("%s is now registered for %s.", username, testTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
	}
}

func ChangeRegistrationTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		regID, err := strconv.ParseInt(r.FormValue("registration_id"), 10, 64)
		if err != nil || regID == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid registration selection."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var targetTestID int64
		if tidStr := r.FormValue("test_id"); tidStr != "" {
			targetTestID, err = strconv.ParseInt(tidStr, 10, 64)
			if err != nil || targetTestID == 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selection."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
				return
			}
		}

		if targetTestID == 0 {
			var reg models.TestRegistration
			if err = db.QueryRow(`SELECT user_id, test_id FROM test_registrations WHERE id = ?`, regID).Scan(&reg.UserID, &reg.TestID); err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
				return
			}
			targetTestID, err = findNextNotPassedTest(db, course.ID, reg.UserID)
			if err != nil || targetTestID == 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not determine default test. Please select one."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
				return
			}
		}

		var testCourseID int64
		if err := db.QueryRow(`SELECT course_id FROM tests WHERE id = ?`, targetTestID).Scan(&testCourseID); err != nil || testCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selection."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var reg models.TestRegistration
		var currentTestID int64
		if err = db.QueryRow(`SELECT user_id, test_id FROM test_registrations WHERE id = ?`, regID).Scan(&reg.UserID, &currentTestID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		if targetTestID == currentTestID {
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var duplicate int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`, reg.UserID, targetTestID, testDateID).Scan(&duplicate)
		if duplicate > 0 {
			var oldTitle, newTitle, username string
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, currentTestID).Scan(&oldTitle)
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, targetTestID).Scan(&newTitle)
			db.QueryRow(`SELECT u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.user_id = ? AND cu.course_id = ?`, reg.UserID, course.ID).Scan(&username)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, newTitle)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		if _, err := db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, targetTestID, regID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not change test."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		var oldTitle, username string
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, currentTestID).Scan(&oldTitle)
		db.QueryRow(`SELECT u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.user_id = ? AND cu.course_id = ?`, reg.UserID, course.ID).Scan(&username)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registration for %s moved to %s.", username, oldTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
	}
}
