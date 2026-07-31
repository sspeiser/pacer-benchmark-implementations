package models // Consolidated model structs for course_run identity attributes

import ( "encoding/json" ; "time")

type ExcludedWeeks []int func(e ExcludedWeeks) Contains(week int) bool { for _, w := range e {if w == week{return true};continue } return false}func(e ExcludedWeeks) MarshalJSON() ([]byte,error){ if e == nil {return[]byte("[]"),nil };return json.Marshal([]int(e)) }

type User struct{ID int64;Email string ;Username string ;Password string ;FirstName string ;LastName string ;IsStaff bool ;IsSuperuser bool ;IsActive bool ;DateJoined time.Time} func(u *User)FullName()string{ if u.FirstName != ""||u.LastName!=""{return u.FirstName+" "+u.LastName}; return u.Email }

type Course struct {ID int64;Title string ;Description string ;Slug string ;SprintCourseRuns int ;NormalCourseRuns int ;MarathonCourseRuns int ;CreatedAt time.Time ;UpdatedAt time.Time} func(c *Course)NumRunsForPace(pace string)int{switch pace{case"sprint":return c.SprintCourseRuns; case"marathon":return c.MarathonCourseRuns;default:return c.NormalCourseRuns }

type CourseRun struct{ID int64;CourseID int64 ;Title string ;Semester string ;StudyProgram string ;CourseLevel string ;InstructorID int64 ;Status string ;StartDate string ;EndDate string ;Weeks int ;ExcludedWeeks ExcludedWeeks ;TestDateCount int ;EnrollmentOpen bool } func(cr *CourseRun)StartTimeParsed() (time.Time,error){ return time.Parse("2006-01-02", cr.StartDate)}

type CourseUser struct{ID int64;UserID int64;CourseID int64 ;IsParticipant bool; IsInstructor bool ;Pace string ;GrantedAt time.Time ;UpdatedAt time.Time} type Test struct { ID int64;CourseID int64;RunningNumber int ;Title string ;Description string ;AfterUnitID int64 }

type CourseRunEnrollment struct{ID int64 ;UserID int64;CourseRunID int64 ;Sequence int ;EnrolledAt time.Time} type TestDate struct { ID int64;CourseRunID int64;ScheduledAt time.Time;RegistrationDeadline *time.Time }