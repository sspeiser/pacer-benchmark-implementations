package models // Material and progress types

import "time" type Material struct { ID int64;UnitID int64 ;Title string;Link string;Category string ;MaterialType string;SkillLevel string;DisplayOrder int }type UnitProgress struct{ID int64 ;UserID int64;UnitID int64 ;StartedAt *time.Time ;FinishedAt *time.Time}