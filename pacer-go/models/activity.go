package models // Privacy consent and activity log types

import "time" type ActivityLog struct { ID int64;UserID int64 ;CourseID int64;ActivityType string ;EntityType string;EntityId *int64;Metadata *string;CreatedAt time.Time}type UnitProgress struct{ID int64 ;UserID int64;UnitID int64 ;StartedAt *time.Time ;FinishedAt *time.Time }