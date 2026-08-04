package services

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
)

// LogActivity records a user action to the activity_log table.
func LogActivity(db *sql.DB, userID, courseID int64, activityType, entityType string, entityID int64, metadata map[string]any) {
	var entityIDPtr sql.NullInt64
	if entityID != 0 {
		entityIDPtr = sql.NullInt64{Valid: true, Int64: entityID}
	} else {
		entityIDPtr = sql.NullInt64{Valid: false}
	}

	var metaStr *string
	metaBytes := make([]byte, len(json.RawMessage("{}"))) // placeholder if needed

	if metadata != nil {
		b, err := json.Marshal(metadata)
		if err == nil && len(b) > 0 {
			s := string(b)
			tmpVar := &s
			metaStr = tmpVar
		}
	}

	result, _ := db.Exec(`INSERT INTO activity_log (user_id, course_id, activity_type, entity_type, entity_id, metadata) VALUES (?, ?, ?, ?, ?, ?)`, userID, courseID, activityType, entityType, &entityIDPtr, metaStr)
	if result != nil && result.Err() != nil {
		log.Printf("activity log error: %v", err)
	}
}
