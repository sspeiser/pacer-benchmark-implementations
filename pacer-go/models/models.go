package models

import (
	"encoding/json"
	"time"
)

// User represents a user account.
type User struct {
	ID          int64
	Email       string
	Username    string
	Password    string
	FirstName   string
	LastName    string
	IsStaff     bool
	IsSuperuser bool
	IsActive    bool
	DateJoined  time.Time
}

func (u *User) FullName() string {
	if u.FirstName != "" || u.LastName != "" {
		return u.FirstName + " " + u.LastName
	}
	return u.Email
}

func (u *User) DisplayName() string {
	name := u.FullName()
	if name != " " {
		return name
	}
	return u.Email
}

// Course represents a course.
type Course struct {
	ID               int64
	Title            string
	Description      string
	Slug             string
	SprintCourseRuns int
	NormalCourseRuns int
	MarathonCourseRuns int
	CreatedAt        time.Time
	UpdatedAt        time.Time
}

// NumRunsForPace returns the required number of course runs for the given pace.
func (c *Course) NumRunsForPace(pace string) int {
	switch pace {
	case "sprint":
		return c.SprintCourseRuns
	case "marathon":
		return c.MarathonCourseRuns
	default:
		return c.NormalCourseRuns
	}
}

// CourseUser represents a user's role in a course.
type CourseUser struct {
	ID            int64
	UserID        int64
	CourseID      int64
	IsParticipant bool
	IsInstructor  bool
	Pace          string
	GrantedAt     time.Time
	UpdatedAt     time.Time
}

// CourseAccessRequest represents a pending access request.
type CourseAccessRequest struct {
	ID          int64
	UserID      int64
	CourseID    int64
	RequestedAt time.Time
	// Populated on join
	User *User
}

// Unit represents a course unit.
type Unit struct {
	ID            int64
	CourseID      int64
	RunningNumber int
	Title         string
	CreatedAt     time.Time
	UpdatedAt     time.Time
}

// LearningGoal represents a learning goal within a unit.
type LearningGoal struct {
	ID           int64
	UnitID       int64
	Description  string
	DisplayOrder int
}

// Material represents a learning material linked to a unit.
type Material struct {
	ID           int64
	UnitID       int64
	Title        string
	Link         string
	Category     string
	MaterialType string
	SkillLevel   string
	DisplayOrder int
}

// Test represents an assessment test.
type Test struct {
	ID            int64
	CourseID      int64
	RunningNumber int
	Title         string
	Description   string
	AfterUnitID   int64
}

// ExcludedWeeks is a helper type for JSON-serialized excluded week numbers.
type ExcludedWeeks []int

func (e ExcludedWeeks) Contains(week int) bool {
	for _, w := range e {
		if w == week {
			return true
		}
	}
	return false
}

func (e ExcludedWeeks) MarshalJSON() ([]byte, error) {
	if e == nil {
		return []byte("[]"), nil
	}
	return json.Marshal([]int(e))
}

// CourseRun represents a course run (a scheduled occurrence of a course).
type CourseRun struct {
	ID             int64
	CourseID       int64
	Title          string
	StartDate      string // stored as TEXT (YYYY-MM-DD)
	EndDate        string
	Weeks          int
	ExcludedWeeks  ExcludedWeeks
	TestDateCount  int
	EnrollmentOpen bool
	// Identity attributes (spec 002)
	Semester      *string `json:"semester,omitempty"`
	StudyProgram  *string `json:"study_program,omitempty"`
	CourseLevel   *string `json:"course_level,omitempty"`
	InstructorID  *int64  `json:"instructor_id,omitempty"` // assigned instructor
	Status        string  `json:"status"`                   // active, completed, demo
}

// SemesterValue returns the semester as a string (or empty).
func (cr *CourseRun) SemesterValue() string {
	if cr.Semester == nil {
		return ""
	}
	return *cr.Semester
}

// StudyProgramValue returns the study program as a string (or empty).
func (cr *CourseRun) StudyProgramValue() string {
	if cr.StudyProgram == nil {
		return ""
	}
	return *cr.StudyProgram
}

// CourseLevelValue returns the course level as a string (or empty).
func (cr *CourseRun) CourseLevelValue() string {
	if cr.CourseLevel == nil {
		return ""
	}
	return *cr.CourseLevel
}

// InstructorIDValue returns the instructor ID or 0.
func (cr *CourseRun) InstructorIDValue() int64 {
	if cr.InstructorID == nil {
		return 0
	}
	return *cr.InstructorID
}

// NeedsReview checks if any of the key identity attributes are missing.
func (cr *CourseRun) NeedsReview() bool {
	return cr.Semester == nil || cr.StudyProgram == nil ||
		cr.CourseLevel == nil || cr.InstructorID == nil
}

// SemesterNeedsReview returns true if semester is not set.
func (cr *CourseRun) SemesterNeedsReview() bool { return cr.Semester == nil }

// StudyProgramNeedsReview returns true if study program is not set.
func (cr *CourseRun) StudyProgramNeedsReview() bool { return cr.StudyProgram == nil }

// CourseLevelNeedsReview returns true if course level is not set.
func (cr *CourseRun) CourseLevelNeedsReview() bool { return cr.CourseLevel == nil }

// InstructorNeedsReview returns true if instructor is not set.
func (cr *CourseRun) InstructorNeedsReview() bool { return cr.InstructorID == nil }

// StatusBadge returns the display version of the status.
func (cr *CourseRun) StatusBadge() string {
	switch cr.Status {
	case "active":
		return "Active"
	case "completed":
		return "Completed"
	case "demo":
		return "Demo"
	default:
		return cr.Status
	}
}

// StatusClass returns a CSS class for the status badge.
func (cr *CourseRun) StatusClass() string {
	switch cr.Status {
	case "active":
		return "status-active"
	case "completed":
		return "status-completed"
	case "demo":
		return "status-demo"
	default:
		return "status-grey"
	}
}

// StartDateParsed parses the StartDate string into time.Time.
func (cr *CourseRun) StartDateParsed() (time.Time, error) {
	return time.Parse("2006-01-02", cr.StartDate)
}

// CourseRunEnrollment links a user to a course run.
type CourseRunEnrollment struct {
	ID          int64
	UserID      int64
	CourseRunID int64
	Sequence    int
	EnrolledAt  time.Time
	// Populated on join
	CourseRun *CourseRun
}

// TestDate represents a scheduled test date.
type TestDate struct {
	ID                   int64
	CourseRunID          int64
	ScheduledAt          time.Time
	RegistrationDeadline *time.Time
}

// UnitProgress tracks a user's progress on a unit.
type UnitProgress struct {
	ID         int64
	UserID     int64
	UnitID     int64
	StartedAt  *time.Time
	FinishedAt *time.Time
}

// LearningGoalProgress tracks whether a user achieved a learning goal.
type LearningGoalProgress struct {
	ID             int64
	UserID         int64
	LearningGoalID int64
	AchievedAt     time.Time
}

// TestRegistration links a user's registration for a specific test at a date.
type TestRegistration struct {
	ID           int64
	UserID       int64
	TestID       int64
	TestDateID   int64
	RegisteredAt time.Time
}

// TestResult records the outcome of a test registration.
type TestResult struct {
	ID                 int64
	TestRegistrationID int64
	Attended           bool
	Score              *float64
	Passed             *bool
	Notes              string
	RecordedAt         time.Time
	RecordedByID       int64
}

// ActivityLog records user actions within a course.
type ActivityLog struct {
	ID           int64
	UserID       int64
	CourseID     int64
	ActivityType string
	EntityType   string
	EntityID     *int64
	Metadata     *string
	CreatedAt    time.Time
}

// PrivacyConsent records that a user has accepted the privacy policy.
type PrivacyConsent struct {
	ID             int64
	UserID         int64
	ConsentGivenAt time.Time
	PolicyVersion  string
	IPAddress      *string
}
