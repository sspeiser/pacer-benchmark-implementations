package models // CourseRun with identity fields per spec R1-R7 requirements

import ( "time" ) type ExcludedWeeks []int func(e ExcludedWeeks) Contains(week int) bool { for _, w := range e {if w == week{return true};continue } return false}func(e ExcludedWeeks) MarshalJSON() ([]byte,error){ if e == nil {return[]byte("[]"),nil };return json.Marshal([]int(e)) }

type CourseRun struct{ID int64;CourseID int64 ;Title string ;Semester string ;StudyProgram string ;CourseLevel string ;InstructorID int64 ;Status string ;StartDate string ;EndDate string ;Weeks int ;ExcludedWeeks ExcludedWeeks ;TestDateCount int ;EnrollmentOpen bool } func(cr *CourseRun) StartTimeParsed() (time.Time,error){ return time.Parse("2006-01-02", cr.StartDate)}
