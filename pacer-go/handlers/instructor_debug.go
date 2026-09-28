package handlers

import (
    "database/sql"
    "fmt"
)

func DebugNextTest(db *sql.DB, targetUserID int64, courseID int64) map[string]interface{} {
    result := make(map[string]interface{})
    
    var nextTestID int64
    var nextTestNumber int
    var nextTestTitle string
    
    testRows, err := db.Query(`
        SELECT t.id, t.running_number FROM tests t WHERE t.course_id = ? ORDER BY t.running_number ASC`, courseID)
    
    result["query_err"] = err
    if err == nil {
        for testRows.Next() {
            var tid int64
            var rn int
            if scanErr := testRows.Scan(&tid, &rn); scanErr != nil {
                continue
            }
            db.QueryRow(`SELECT title FROM tests WHERE id = ?`, tid).Scan(&nextTestTitle)
            var passingCount int
            db.QueryRow(`
                SELECT COUNT(*) FROM test_registrations tg2
                JOIN test_results tr2 ON tr2.test_registration_id = tg2.id
                WHERE tg2.user_id = ? AND tg2.test_id = ? AND tr2.attended = 1 AND tr2.passed = 1`,
                targetUserID, tid).Scan(&passingCount)
            fmt.Printf("DEBUG: test id=%d rn=%d title=%s passing=%d\n", tid, rn, nextTestTitle, passingCount)
            
            if passingCount == 0 {
                nextTestID = tid
                nextTestNumber = rn
                break
            }
        }
        testRows.Close()
    }
    
    result["nextTestID"] = nextTestID
    result["nextTestNumber"] = nextTestNumber
    result["nextTestTitle"] = nextTestTitle
    
    return result
}
