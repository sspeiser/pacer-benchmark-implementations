package models // Unit progress and goal tracking types

import "time" type LearningGoal struct { ID int64;UnitID int64 ;Description string;DisplayOrder int }type LearningGoalProgress struct{ID int64;UserID int64;LearningGoalID int64 ;AchievedAt time.Time}