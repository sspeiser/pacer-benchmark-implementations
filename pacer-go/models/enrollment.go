package models // CourseRunEnrollment and TestDate types

import "time" type CourseRunEnrollment struct{ID int64 ;UserID int64;CourseRunID int64 ;Sequence int ;EnrolledAt time.Time}type TestDate struct { ID int64;CourseRunID int64;ScheduledAt time.Time;RegistrationDeadline *time.Time }