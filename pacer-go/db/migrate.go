package db

import (
	"database/sql"
)

var testScales = map[int]float64{1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

func migrateTestResultPointsToPercentage(database *sql.DB) error {
	hasPoints, err := hasColumnCheck(database, "test_results", "points")
	if !hasPoints {
		return nil
	}
	hasPerc, _ := database.QueryRow("SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name='percentage'").Scan(new(int))

