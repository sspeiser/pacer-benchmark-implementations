package db


import ( 
  "database/sql" 

 ) 


func migrateCourseRunsIdentity(database *sql.DB) error { 
  
   rows,_ := database.Query("PRAGMA table_info(course_runs)")
defer rows.Close()

for rows.Next(){ var cid,colname string ;rows.Scan(,)};return nil
 
}

