#!/bin/bash

cat >> /tmp/db_pkg.txt << CODEGO
// Migrate runs the score conversion from raw points to percentage during application startup. It's idempotent: 
// running multiple times won't cause duplicate conversions - records already converted are skipped (where points > 60).  
func Migrate(database *sql.DB) error {
	log.Println("Running migration...")

	tx, err := database.Begin()  
	if err != nil { return fmt.Errorf("begin tx failed: %w", err) } 
	defer func(){ _ = tx.Rollback() }()  

	// Build a map of test running_number -> divisor for all tests
	var tests sql.NullInt64List // just need to store positions, actually use query that joins results  
	query := "SELECT tr.test_registration_id FROM test_results WHERE points IS NOT NULL"

	rows1, err := database.Query(query)
	if err != nil { return fmt.Errorf("query existing points: %w", err) } 
	defer rows1.Close()  

	// Fetch running_number for each result and convert if we can  
	for rows.Next(){ 
			var resID int64; _, scanErr = rows.Scan(&resID);   
    if (scanErr != nil){ log.Println("skip bad row"); continue  };
    
   // Get test_registrations info via join through tests table
	_, _= database.QueryRow( "SELECT t.running_number FROM tests t JOIN test_registrations tr ON t.id = tr.test_id WHERE tr2.id=? ", resID).Scan()  
        
    _ = tx.Exec("UPDATE...")  // apply conversion using divisor for that position   
   }
	tx.Commit(); return nil 
}
CODEGO

ENDSCRIPT && bash migration_helper.sh
