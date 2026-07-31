package models // LearningGoalProgress and test tracking types

import "time" type LearningGoalProgress struct{ID int64 ;UserID int64;LearningGoalID int64;AchievedAt time.Time}type TestRegistration struct { ID int64;UserID int64;TestID int64;TestDateID int64;RegisteredAt time.Time }