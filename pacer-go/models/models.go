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

	// Identity attributes for a course run: semesters, study program, and level.
	Semester       string `json:"semester,omitempty"` // "2026-WS" or "2026-SS" (required if status != 'demo')
	StudyProgram   string `json:"study_program,omitempty"`     // e.g. BIF / BWI
	CourseLevel    string `json:"course_level,omitempty"`      // e.g. PRO-1 / PRO-2
	InstructorID   int64  `json:"instructor_id,omitempty"`     // ID of the assigned instructor (staff + course instructors)
	Status         string `json:"status"`                     // 'active', 'completed', or 'demo'
}

// StartDateParsed parses the StartDate string into time.Time.
func (cr *CourseRun) StartDateParsed() (time.Time, error) {
	return time.Parse("2006-01-02", cr.StartDate)
}

// Status returns a display-friendly label for the status badge: "Active" / "Completed" / "Demo".
func (cr *CourseRun) StatusBadge() string {
	switch cr.Status {
	case "completed":
		return "Completed"
	case "demo":
		return "Demo"
	default:
		return "Active"
	}
}

// NeedsReview checks if any of the required identity attributes are unset.
func (cr *CourseRun) NeedsReview() bool {
	if cr.Status == "completed" && ((cr.Semester == "") || (cr.StudyProgram == "") || (cr.CourseLevel == "")) {
		return true
	}
	// Demo runs don't need semester, but still require study_program and course_level.
	if cr.Status != "demo" && cr.InstructorID == 0 {
		return true
	}
	return false
}

func (cr *CourseRun) NeedsReviewSemester() bool    { return cr.Semester == "" }
func (cr *CourseRun) NeedsReviewStudyProgram() bool { return cr.StudyProgram == "" }
func (cr *CourseRun) NeedsReviewCourseLevel() bool  { return cr.CourseLevel == "" }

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
	Percentage         *float64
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
