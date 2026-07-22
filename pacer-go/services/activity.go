package services

import (
	"database/sql"
	"encoding/json"
	"log"
)

// LogActivity records a user action to the activity_log table.
// entityType and entityID are optional (pass "" and 0 to omit).
// metadata is optional (pass nil to omit).
func LogActivity(db *sql.DB, userID, courseID int64, activityType, entityType string, entityID int64, metadata map[string]any) {
	var entityIDPtr *int64
	if entityID != 0 {
		entityIDPtr = &entityID
	}
	var metaStr *string
	if metadata != nil {
		b, err := json.Marshal(metadata)
		if err == nil {
			s := string(b)
			metaStr = &s
		}
	}

	_, err := db.Exec(`
		INSERT INTO activity_log (user_id, course_id, activity_type, entity_type, entity_id, metadata)
		VALUES (?, ?, ?, ?, ?, ?)`,
		userID, courseID, activityType, entityType, entityIDPtr, metaStr,
	)
	if err != nil {
		log.Printf("activity log error: %v", err)
	}
}
