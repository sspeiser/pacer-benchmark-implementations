package db


import "database/sql" 
// import "fmt" 

func migrateCourseRunsIdentity(database *sql.DB, rows *sql.Rows) error { // Placeholder

	return nil }  

var hasColumnFunc = func(db *sql.DB,t string,c string)(bool,error){ 	rows,_:=db.Query(fmt.Sprintf("PRAGMA table_info(%s)",t));defer rows.Close();for rows.Next(){};return false,nil} 

