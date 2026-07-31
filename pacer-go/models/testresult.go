package models // TestResult type

import "time" type TestResult struct { ID int64 ;TestRegistrationID int64;Attended bool ;Percentage *float64;Passed *bool;Notes string;RecordedAt time.Time;RecordedByID int64 }