package handlers

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"html/template"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"pacer/models"
)

// ContextKey is a typed key for context values.
type contextKey string

const userContextKey contextKey = "user"

// PageData is the generic data struct passed to all templates.
type PageData struct {
	User       *models.User
	CourseUser *models.CourseUser
	Course     *models.Course
	Flash      []FlashMessage
	ActiveTab  string
	Data       map[string]any
	// InstructorMenuRuns holds the Active runs the current user is the assigned
	// instructor of, for the course menu. Populated automatically by the
	// renderer when the viewer is an instructor of the course.
	InstructorMenuRuns []MenuRun
	// CanChangeEnrollments indicates whether the current user may create or edit
	// a course run, or enroll, move, or remove participants on any run of the
	// course (set by the handler before rendering).
	CanChangeEnrollments bool
}

// MenuRun is a single course-run entry in the instructor course menu.
type MenuRun struct {
	ID    int64
	Title string
}

// FlashMessage is a single-use UI notification.
type FlashMessage struct {
	Type    string // success, error, warning, info
	Message string
}

// TemplateRenderer is the interface for rendering templates.
type TemplateRenderer interface {
	Render(w http.ResponseWriter, name string, data PageData)
}

// DefaultRenderer wraps html/template.Template.
// It holds a base template (base.html + funcMap) and clones it per render,
// then parses the specific page template into the clone. This prevents
// {{define "content"}} blocks from different pages from colliding in one set.
type DefaultRenderer struct {
	base *template.Template
	db   *sql.DB
}

// NewRenderer creates a renderer from a pre-parsed base template.
func NewRenderer(base *template.Template, db *sql.DB) *DefaultRenderer {
	return &DefaultRenderer{base: base, db: db}
}

// Render writes the template to the response.
func (r *DefaultRenderer) Render(w http.ResponseWriter, name string, data PageData) {
	// Populate the instructor course menu (Active runs the viewer lectures)
	// for every course page an instructor sees.
	if r.db != nil && data.Course != nil && data.User != nil &&
		data.CourseUser != nil && data.CourseUser.IsInstructor {
		data.InstructorMenuRuns = loadInstructorMenuRuns(r.db, data.Course.ID, data.User.ID)
	}

	cloned, err := r.base.Clone()
	if err != nil {
		log.Printf("template clone error: %v", err)
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}
	if _, err := cloned.ParseFiles("templates/" + name); err != nil {
		log.Printf("template parse error (%s): %v", name, err)
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	if err := cloned.ExecuteTemplate(w, name, data); err != nil {
		log.Printf("template error (%s): %v", name, err)
		http.Error(w, "template error", http.StatusInternalServerError)
	}
}

// sessionSecret returns the HMAC secret from env or a dev fallback.
func sessionSecret() []byte {
	s := os.Getenv("SESSION_SECRET")
	if s == "" {
		s = "dev-secret-change-me-in-production"
	}
	return []byte(s)
}

// signValue creates an HMAC-SHA256 signature over value.
func signValue(value string) string {
	mac := hmac.New(sha256.New, sessionSecret())
	mac.Write([]byte(value))
	return base64.URLEncoding.EncodeToString(mac.Sum(nil))
}

// verifyValue checks a value+signature pair.
func verifyValue(value, sig string) bool {
	expected := signValue(value)
	return hmac.Equal([]byte(expected), []byte(sig))
}

// SetSession sets a signed session cookie with the user ID.
func SetSession(w http.ResponseWriter, userID int64) {
	val := strconv.FormatInt(userID, 10)
	sig := signValue(val)
	cookie := val + "." + sig
	http.SetCookie(w, &http.Cookie{
		Name:     "session",
		Value:    cookie,
		Path:     "/",
		HttpOnly: true,
		SameSite: http.SameSiteLaxMode,
		MaxAge:   86400 * 30,
	})
}

// ClearSession deletes the session cookie.
func ClearSession(w http.ResponseWriter) {
	http.SetCookie(w, &http.Cookie{
		Name:    "session",
		Value:   "",
		Path:    "/",
		Expires: time.Unix(0, 0),
		MaxAge:  -1,
	})
}

// GetSessionUserID reads and validates the session cookie, returning the user ID.
func GetSessionUserID(r *http.Request) (int64, bool) {
	cookie, err := r.Cookie("session")
	if err != nil {
		return 0, false
	}
	parts := strings.SplitN(cookie.Value, ".", 2)
	if len(parts) != 2 {
		return 0, false
	}
	val, sig := parts[0], parts[1]
	if !verifyValue(val, sig) {
		return 0, false
	}
	id, err := strconv.ParseInt(val, 10, 64)
	if err != nil {
		return 0, false
	}
	return id, true
}

// GetSessionUser loads the user from DB based on session cookie.
func GetSessionUser(r *http.Request, db *sql.DB) (*models.User, bool) {
	// Try context first (set by middleware)
	if u, ok := r.Context().Value(userContextKey).(*models.User); ok && u != nil {
		return u, true
	}
	id, ok := GetSessionUserID(r)
	if !ok {
		return nil, false
	}
	var user models.User
	err := db.QueryRow(`
		SELECT id, email, username, password, first_name, last_name,
		       is_staff, is_superuser, is_active, date_joined
		FROM users WHERE id = ? AND is_active = 1`, id).Scan(
		&user.ID, &user.Email, &user.Username, &user.Password,
		&user.FirstName, &user.LastName, &user.IsStaff, &user.IsSuperuser,
		&user.IsActive, &user.DateJoined,
	)
	if err != nil {
		return nil, false
	}
	return &user, true
}

// MustGetUser retrieves the user from context (panics if not set — only call after auth middleware).
func MustGetUser(r *http.Request) *models.User {
	u := r.Context().Value(userContextKey).(*models.User)
	return u
}

// WithUser stores the user in the request context.
func WithUser(r *http.Request, user *models.User) *http.Request {
	return r.WithContext(context.WithValue(r.Context(), userContextKey, user))
}

// SetFlash sets a flash message cookie (JSON-encoded, signed).
func SetFlash(w http.ResponseWriter, msg FlashMessage) {
	data, _ := json.Marshal([]FlashMessage{msg})
	val := base64.URLEncoding.EncodeToString(data)
	sig := signValue(val)
	http.SetCookie(w, &http.Cookie{
		Name:     "flash",
		Value:    val + "." + sig,
		Path:     "/",
		HttpOnly: true,
		SameSite: http.SameSiteLaxMode,
		MaxAge:   60,
	})
}

// ConsumeFlash reads and clears the flash cookie.
func ConsumeFlash(w http.ResponseWriter, r *http.Request) []FlashMessage {
	cookie, err := r.Cookie("flash")
	if err != nil {
		return nil
	}
	// Clear it
	http.SetCookie(w, &http.Cookie{
		Name:    "flash",
		Value:   "",
		Path:    "/",
		Expires: time.Unix(0, 0),
		MaxAge:  -1,
	})

	parts := strings.SplitN(cookie.Value, ".", 2)
	if len(parts) != 2 {
		return nil
	}
	val, sig := parts[0], parts[1]
	if !verifyValue(val, sig) {
		return nil
	}
	data, err := base64.URLEncoding.DecodeString(val)
	if err != nil {
		return nil
	}
	var msgs []FlashMessage
	if err := json.Unmarshal(data, &msgs); err != nil {
		return nil
	}
	return msgs
}

// loadInstructorMenuRuns returns the Active runs of the course whose assigned
// instructor is the given user, for the instructor course menu.
func loadInstructorMenuRuns(db *sql.DB, courseID, userID int64) []MenuRun {
	rows, err := db.Query(`
		SELECT id, title FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND status = 'active'
		ORDER BY title ASC, id ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var runs []MenuRun
	for rows.Next() {
		var m MenuRun
		if err := rows.Scan(&m.ID, &m.Title); err != nil {
			continue
		}
		runs = append(runs, m)
	}
	return runs
}

// LoadCourseAndCourseUser loads a course by slug and the current user's role.
// Returns nil course if not found (caller should return 404).
func LoadCourseAndCourseUser(db *sql.DB, slug string, userID int64) (*models.Course, *models.CourseUser, error) {
	var c models.Course
	err := db.QueryRow(`
		SELECT id, title, description, slug, sprint_course_runs, normal_course_runs, marathon_course_runs,
		       created_at, updated_at
		FROM courses WHERE slug = ?`, slug).Scan(
		&c.ID, &c.Title, &c.Description, &c.Slug,
		&c.SprintCourseRuns, &c.NormalCourseRuns, &c.MarathonCourseRuns,
		&c.CreatedAt, &c.UpdatedAt,
	)
	if err == sql.ErrNoRows {
		return nil, nil, nil
	}
	if err != nil {
		return nil, nil, err
	}

	var cu models.CourseUser
	err = db.QueryRow(`
		SELECT id, user_id, course_id, is_participant, is_instructor, pace, granted_at, updated_at
		FROM course_users WHERE user_id = ? AND course_id = ?`, userID, c.ID).Scan(
		&cu.ID, &cu.UserID, &cu.CourseID, &cu.IsParticipant, &cu.IsInstructor,
		&cu.Pace, &cu.GrantedAt, &cu.UpdatedAt,
	)
	if err == sql.ErrNoRows {
		return &c, nil, nil
	}
	if err != nil {
		return &c, nil, err
	}
	return &c, &cu, nil
}

// IsInstructorOrStaff reports whether a logged-in user is a staff member of the
// application or an instructor for the given course.
func IsInstructorOrStaff(user *models.User, courseID int64, cu *models.CourseUser) bool {
	if user.IsStaff {
		return true
	}
	if cu != nil && cu.IsInstructor {
		return true
	}
	return false
}
