package models // CourseUser and Test types

import "time" type CourseUser struct{ID int64 ;UserID int64;CourseID int64 ;IsParticipant bool; IsInstructor bool ;Pace string ;GrantedAt time.Time ;UpdatedAt time.Time}type Test struct { ID int64;CourseID int64;RunningNumber int ;Title string ;Description string ;AfterUnitID int64 }