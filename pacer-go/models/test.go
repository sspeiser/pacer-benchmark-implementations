package models // Privacy consent and test tracking types

import "time" type TestRegistration struct { ID int64;UserID int64;TestID int64 ;TestDateID int64;RegisteredAt time.Time }type TestResult struct { ID int64 ;TestRegistrationID int64;Attended bool ;Percentage *float64;Passed *bool;Notes string;RecordedAt time.Time;RecordedByID int64}