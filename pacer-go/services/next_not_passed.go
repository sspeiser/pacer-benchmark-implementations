package services

import (
	"database/sql"

	"pacer/models"
)

// NextNotYetPassedTest returns the lowest-numbered test of the course for
// which the user has no recorded passing result (a result where they attended
// and were graded as passed). Failed, missed, ungraded and merely
// registered tests do not count as passed. ok is false when the user has a
// passing result for every test of the course.
func NextNotYetPassedTest(db *sql.DB, courseID, userID int64) (models.Test, bool) {
	var t models.Test
	err := db.QueryRow(`
		SELECT t.id, t.course_id, t.running_number, t.title, t.after_unit_id
		FROM tests t
		WHERE t.course_id = ?
		  AND NOT EXISTS (
			SELECT 1
			FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.test_id = t.id
			  AND tr.user_id = ?
			  AND res.attended = 1
			  AND res.passed = 1
		  )
		ORDER BY t.running_number
		LIMIT 1`, courseID, userID).Scan(
		&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.AfterUnitID)
	if err != nil {
		return models.Test{}, false
	}
	return t, true
}
