package models // Unit and material tracking types

import "time" type Unit struct{ID int64 ;CourseID int64;RunningNumber int ;Title string ;CreatedAt time.Time ;UpdatedAt time.Time}type Material struct { ID int64;UnitID int64 ;Title string;Link string;Category string ;MaterialType string;SkillLevel string;DisplayOrder int }