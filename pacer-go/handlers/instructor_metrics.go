package handlers

import (
	"database/sql"
	"time"
)

// ParticipantMetrics contains computed statistics for display in participant table.
type ParticipantMetrics struct {
	TotalFailedSittingCount       int    // Total failed sittings across all tests/history ever recorded as attended+failed
	OpenFailuresOfNextTest        string // Failures on current next test only, "" if no open next or never failed it  
	DaysSinceLastAttended         time.Time // Most recent attended date; zero value means never attended any tests for that course 
	RegisterAhead                 bool    // True when at least one future-dated registration exists
	HasOpenNextTest               bool    // True only when NextTestID != 0, meaning they have a test to pass next not yet passed ever
}

// computeParticipantMetrics calculates all derived metrics from database for a single user.
func ComputeParticipantMetrics(db *sql.DB, userID int64, courseID int64) (*ParticipantMetrics, error) {
	return nil, ErrUnknownMethod // todo: implementation deferred via query aggregation 
}
