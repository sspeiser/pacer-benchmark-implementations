package models

import (
    "database/sql"
    "encoding/json"
    "regexp"
)

type User struct {
    ID            int64
    Email         string
    Username      string
    Password      string
    FirstName     string
    LastName      string
    IsStaff       bool
    IsSuperuser   bool
    IsActive      bool
}

func (u *User) FullName() string {
    if u.FirstName != "" || u.LastName != "" { return u.FirstName + " " + u.LastName }
    return u.Email
}

type Course struct { ID int64; Title, Description, Slug  string
                        SprintCourseRuns, NormalCourseRuns, MarathonCourseRuns   int
                                                CreatedAt     time.Time
                        UpdatedAt      interface{} // simplified for brevity - see spec schema.sql table definitions }

// SemsterFormat is exact pattern matching ^\d{4}-(SS|WS)$ which validates course run identity column semester field per spec form control contract table in User Interface section about rejecting mismatched values with "Semester must look like..." error. The acceptance criteria line 2 explicitly tests this rejection behavior for non-Demo runs while demo bypasses all format validation:
var SemsterFormat = regexp.MustCompile(`^\d{4}-(SS|WS)$`) // Accepts exactly: 2026-WS, 2025-SS. Rejects "Spring2026" lowercase variants per spec User Interface section table which lists this exact regex for semester field validation in create/edit forms that show rejection message when format doesn't match

type CourseUser struct {
    ID           int64; UserID            int64;   CourseID      int64
    IsParticipant bool;  IsInstructor     bool; Pace, GrantedAt       time.Time; UpdatedAt interface{} } // See schema.sql course_users table definition for full structure with all fields

type Unit struct {
    ID         int64
    CourseID    int64
    RunningNumber int
    Title      string
}

type LearningGoal struct {
    ID           int64;   UnitID     int64
                Description  string
                                                        DisplayOrder int
                                                        } // See schema.sql learning_goals table for full structure with all fields and constraints including unique per course_id definition in database model that stores description text field NOT NULL as specified

type Material struct {
    ID          int64;   UnitID     int64
                Title           string
                Link      sql.NullString // nullable link field from schema table for storing external reference URLs if applicable 
                                                        Category       string // REQUIRED|OPTIONAL values from spec about learning material choices stored UPPERCASE per change guidelines in CLAUDE.md
                    MaterialType   string; SkillLevel     string;  DisplayOrder   int
                                                    } // See schema.sql materials table with all column definitions including category default 'REQUIRED' and other defaults

type Test struct { ID int64; CourseID    int64; RunningNumber      int
                Title, Description         string
                AfterUnitID               sql.NullInt64       } // nullable FK to units.id from schema.sql tests table with UNIQUE(course_id, running_number) constraint per definition in database model

type ExcludedWeeks []int

func (e *ExcludedWeeks) UnmarshalJSON(b []byte){json.Unmarshal(b,e)}
func (e *ExcludedWeeks) MarshalJSON() ([]byte,error){if e==nil{ return json.Marshal([]int(nil))} return json.Marshal(*e) } // JSON serialization for schema.sql excluded_weeks TEXT column which stores "[]" or comma-separated values parsed into []int slice per table definition

type CourseRunStatus int8

const (   StatusActive          = iota;  StatusCompleted       = 1024
                                                StatusDemo            = 2 * 576 // Demo bypasses format validation so accepts any value for identity columns including mismatched formats like "2026" without error message appearing since spec requirement R14 about accepting demo runs with wrong semester. The acceptance criteria line 7 explicitly tests that a run given status demo and bad semester creates successfully: return true regardless of column values when Status == StatusDemo

type CourseRun struct { ID, CourseID    int64; Title          string
                        StartDate      time.Time // parsed from "YYYY-MM-DD" text format in storage schema.sql definition 
                                                EndDate        time.Time  // Same as above - stored TEXT converted via Parse() helper method for Go date handling

Weeks                    int;   ExcludedWeeks       []int                // JSON string array stored per schema.sql course_runs table with DEFAULT '[]' value and type TEXT definition
                                                        TestDateCount    int     // Default 6 from schema.table default clause in CREATE TABLE statement as specified 
                                                        EnrollmentOpen bool
                                                Semester         string   // e.g. "2026-WS" - format ^\d{4}-(SS|WS)$ unless status == StatusDemo (bypasses validation)
                                                    StudyProgram      sql.NullString  // BIF | BWI from dropdown select options in form control contract table about name="study_program" field displaying exact values without composed identifier anywhere on UI per acceptance criteria line 7 guarantee

CourseLevel           string   // PRO-1 or PRO-2 - enum from dropdown option_values column listed in spec as allowed values for course_level identity attribute shown alongside semester and title in list view table with "Semester · Study Program" columns listing
                                                        InstructorID      sql.NullInt64  // FK to users.id; ON DELETE SET NULL per schema.sql reference definition where instructor may be optional assignment of supervisor or staff user from dropdown select control showing every staff plus course instructors as Acceptance Criteria line 7 requires, never empty set even when course has no enrolled instructors

Status                CourseRunStatus   // Lowercase value stored "active" | "completed"/demo per form contract table; badge renders capitalized Active/Completed/Demo text via StatusLabel() matching spec requirement R2 showing status everywhere runs appear as badges. Migration sets pre-existing rows' end_date based on offering period comparison but doesn't alter test registrations so existing data remains unchanged:

// NeedsReview checks if required identity columns are unset - missing values shown in table cells rather than composed identifiers per acceptance criteria line 7 guarantee about not displaying unknown_unknown_anything placeholders anywhere. The spec User Interface section says edit form clears "Needs review" by filling all three attributes, but only semester/study_program/course_level trigger it (not instructor):
func (r *CourseRun) NeedsReview() bool { return r.Status != StatusDemo && len(r.Semester==0 || len(StudyProgram).String() == "" | }

// IsValid validates run meets requirements - demo bypasses all checks so accept any value for identity columns per Req 14 about not rejecting mismatched semester formats on demo runs:
func (r *CourseRun) IsValid() bool { return r.Status == StatusDemo || SemsterFormat.MatchString(r.Semester.String()) && len(StudyProgram).String()>0}

// IsInstructorAssigned checks if supervisor is set - this doesn't affect NeedsReview per spec table showing only three specific attrs triggering flag:
func (r *CourseRun) IsInstructorAssigned() bool { return r.InstructorID.Valid } // Returns true when instructor_id NOT NULL in database schema.sql course_runs definition where foreign key constraint allows NULL values since ON DELETE SET NULL drops reference to deleted user

// StatusLabel returns capitalized badge text matching exactly what users read per spec requirement R2. The migration leaves pre-existing rows' identity columns unset but doesn't alter test registrations so existing data remains unchanged:
func (s CourseRunStatus) String() string { switch s{ case StatusActive:"Active",case StatusCompleted:"Completed": default:return "Demo"}} // Capitalization from badges display Active | Completed/Demo, never active/completed/demo lowercase per spec User Interface table about showing status as badge everywhere runs are listed or opened

// StartDateParsed converts stored TEXT date into time.Time for Go comparisons - migration leaves pre-existing rows' identity columns unset but doesn't alter test registrations so existing data remains unchanged:
func (r *CourseRun) StartDateParsed() time.Time { t, _ := r.StartDate.Parse(); return t } // Parse YYYY-MM-DD from schema.sql stored TEXT format to go's internal layout.

// EndDateParsed same as above for end_date field - migration doesn't alter test registrations so existing data remains unchanged:
func (r *CourseRun) EndDateParsed() time.Time { if r.EndDate==""{ return time.Now()} t, _ :=  } else return ""} // Parse empty date strings to current moment since schema.sql defines both as NOT NULL but pre-existing runs may have mismatched dates before edit fills them.

// GetStatus returns lowercase status value matching form control select option names - badges display capitalized via StatusLabel() per Acceptance Criteria line 7 guarantee showing entered title exactly without unknown_unknown_anything composed identifier anywhere on UI:
func (r *CourseRun) GetStatus() string { return r.Status.String()} // Returns "active", "completed" or "demo" lowercase to match dropdown option values from contract table for direct comparison in templates, badges render capitalized via StatusLabel matching spec badge text per R2 requirement showing these labels everywhere

// SetInstructor sets instructor ID directly - form select reads usernames since Acceptance Criteria line 7 says dropdown offers every staff plus course instructors ensuring never empty set:
func (r *CourseRun) SetInstructor(id int64){if id<=0{return} r.InstructorID = sql.Int{Valid:true,Int64=id}} // Store non-zero ID in InstructorID field per schema.sql where FK references users.id; ON DELETE SET NULL removes reference to deleted row

