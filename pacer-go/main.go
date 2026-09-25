package main

import (
	"database/sql"
	"fmt"
	"html/template"
	"log"
	"net/http"
	"os"
	"regexp"
	"strings"
	"time"

	"pacer/db"
	"pacer/handlers"
	"pacer/models"

	_ "modernc.org/sqlite"
)

func main() {
	// Config
	dbPath := getenv("DATABASE_PATH", "pacer.db")
	port := getenv("PORT", "8080")

	// Database
	database, err := db.Open(dbPath)
	if err != nil {
		log.Fatalf("database: %v", err)
	}
	defer database.Close()

	// Templates
	tmpl, err := parseTemplates()
	if err != nil {
		log.Fatalf("templates: %v", err)
	}
	renderer := handlers.NewRenderer(tmpl)
	// Wrap renderer to populate instructor sidebar active runs
	wrappedRenderer := wrapRendererWithActiveRuns(renderer, database)

	// Router
	mux := http.NewServeMux()

	// Static files
	mux.Handle("GET /static/", http.StripPrefix("/static/", http.FileServer(http.Dir("static"))))

	// Root redirect
	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "/courses/", http.StatusFound)
	})

	// Auth routes (no auth middleware)
	mux.HandleFunc("GET /accounts/login", handlers.LoginPage(database, wrappedRenderer))
	mux.HandleFunc("POST /accounts/login", handlers.LoginPost(database, wrappedRenderer))
	mux.HandleFunc("GET /logout", handlers.LogoutGet(database))
	mux.HandleFunc("POST /logout", handlers.LogoutPost(database))

	// Legal routes (no auth required for viewing)
	mux.HandleFunc("GET /legal/privacy", handlers.PrivacyPage(database, wrappedRenderer))
	mux.HandleFunc("GET /legal/impressum", handlers.ImpressumPage(database, wrappedRenderer))
	mux.HandleFunc("POST /legal/consent", handlers.ConsentPost(database))

	// Protected routes (auth + privacy consent required)
	mux.HandleFunc("GET /accounts/profile", handlers.ProfilePage(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/", handlers.CourseList(database, wrappedRenderer))

	// Course participant routes
	mux.HandleFunc("GET /courses/{slug}", handlers.CourseOverview(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/{slug}/request-access", handlers.RequestAccessGet(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/request-access", handlers.RequestAccess(database))
	mux.HandleFunc("GET /courses/{slug}/units", handlers.CourseUnits(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/{slug}/units/{n}", handlers.UnitDetail(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/units/{n}/complete", handlers.CompleteUnit(database))
	mux.HandleFunc("POST /courses/{slug}/units/{n}/goals/{goalID}/mark/", handlers.MarkGoal(database))
	mux.HandleFunc("POST /courses/{slug}/units/{n}/materials/{materialID}/click/", handlers.MaterialClick(database))
	mux.HandleFunc("GET /courses/{slug}/tests", handlers.CourseTests(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/tests/enroll/", handlers.EnrollCourseRun(database))
	mux.HandleFunc("POST /courses/{slug}/tests/unenroll/{enrollmentID}/", handlers.UnenrollCourseRun(database))
	mux.HandleFunc("POST /courses/{slug}/tests/register", handlers.RegisterTest(database))
	mux.HandleFunc("POST /courses/{slug}/tests/unregister/{registrationID}/", handlers.UnregisterTest(database))
	mux.HandleFunc("GET /courses/{slug}/help", handlers.HelpPage(database, wrappedRenderer))

	// Instructor routes
	mux.HandleFunc("GET /courses/{slug}/instructor", handlers.InstructorDashboard(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/overview", handlers.InstructorOverview(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/requests", handlers.ManageAccessRequests(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/requests/{id}/approve", handlers.ApproveAccessRequest(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/requests/{id}/reject", handlers.RejectAccessRequest(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/participants", handlers.ManageParticipants(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/participants/{id}/remove/", handlers.RemoveParticipant(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/participants/{id}/change-pace", handlers.ChangeParticipantPace(database))

	// Course-run management routes
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns", handlers.ManageCourseRuns(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/new", handlers.CreateCourseRun(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/new", handlers.CreateCourseRunPost(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/edit/", handlers.EditCourseRun(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/edit/", handlers.EditCourseRunPost(database))

	// Course-run overview
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/overview", handlers.CourseRunOverview(database, wrappedRenderer))

	// Course-run test-dates and schedule
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/testdates/", handlers.CourseRunTestDates(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/schedule", handlers.CourseRunSchedule(database, wrappedRenderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/create-test-dates/", handlers.CreateTestDatesForm(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/create-test-dates/", handlers.CreateTestDatesPost(database))

	// Course-run enrollments
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/enrollments", handlers.CourseRunEnrollments(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/enrollments", handlers.EnrollInRun(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/enrollments/{user_id}/remove/", handlers.RemoveFromRun(database))

	// Legacy test-date routes (kept for backward compatibility)
	mux.HandleFunc("GET /courses/{slug}/instructor/test-dates/{id}/export/", handlers.ExportTestDateCSV(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/test-dates/{id}/results/", handlers.RecordTestResultsForm(database, wrappedRenderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/test-dates/{id}/results/", handlers.RecordTestResultsPost(database))

	// Wrap with middleware
	chain := stripTrailingSlash(privacyConsentMiddleware(database, authMiddleware(database, mux)))

	log.Printf("Starting Pacer on :%s", port)
	if err := http.ListenAndServe(":"+port, chain); err != nil {
		log.Fatalf("server: %v", err)
	}
}

// authMiddleware checks for a valid session and redirects to login if not found.
// Exempt paths: /accounts/, /logout, /legal/, /static/
func authMiddleware(database *sql.DB, next http.Handler) http.Handler {
	exemptPrefixes := []string{
		"/accounts/",
		"/logout",
		"/legal/",
		"/static/",
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path := r.URL.Path
		for _, prefix := range exemptPrefixes {
			if strings.HasPrefix(path, prefix) || path == "/accounts/login" {
				next.ServeHTTP(w, r)
				return
			}
		}

		user, ok := handlers.GetSessionUser(r, database)
		if !ok {
			http.Redirect(w, r, "/accounts/login?next="+r.URL.RequestURI(), http.StatusFound)
			return
		}

		// Store user in context
		r = handlers.WithUser(r, user)
		next.ServeHTTP(w, r)
	})
}

// privacyConsentMiddleware checks that the user has accepted the privacy policy.
// Exempt paths: /accounts/, /logout, /legal/
func privacyConsentMiddleware(database *sql.DB, next http.Handler) http.Handler {
	exemptPrefixes := []string{
		"/accounts/",
		"/logout",
		"/legal/",
		"/static/",
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path := r.URL.Path
		for _, prefix := range exemptPrefixes {
			if strings.HasPrefix(path, prefix) || path == "/accounts/login" {
				next.ServeHTTP(w, r)
				return
			}
		}

		// Get user from context (set by authMiddleware)
		user, ok := handlers.GetSessionUser(r, database)
		if !ok {
			next.ServeHTTP(w, r)
			return
		}

		var count int
		err := database.QueryRow(`SELECT COUNT(*) FROM privacy_consents WHERE user_id = ?`, user.ID).Scan(&count)
		if err != nil || count == 0 {
			http.Redirect(w, r, "/legal/privacy?next="+r.URL.RequestURI(), http.StatusFound)
			return
		}

		next.ServeHTTP(w, r)
	})
}

// slashTerminatedRoutes lists the routes that are intentionally registered
// with a literal trailing slash (matching Django's URLs), keyed by method.
// stripTrailingSlash must leave these untouched. We can't detect this via
// mux.Handler: "/courses/" is registered as a subtree pattern that matches
// (and thus shadows) every nested path ending in "/", so it always reports
// a match even for paths that have no specific slash-terminated route.
var slashTerminatedRoutes = []*regexp.Regexp{
	regexp.MustCompile(`^GET /courses/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/units/[^/]+/goals/[^/]+/mark/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/units/[^/]+/materials/[^/]+/click/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/enroll/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/unenroll/[^/]+/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/unregister/[^/]+/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/participants/[^/]+/remove/$`),
	regexp.MustCompile(`^(GET|POST) /courses/[^/]+/instructor/courseruns/[^/]+/edit/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/courseruns/[^/]+/testdates/$`),
	regexp.MustCompile(`^(GET|POST) /courses/[^/]+/instructor/courseruns/[^/]+/create-test-dates/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/courseruns/[^/]+/enrollments/[^/]+/remove/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/test-dates/[^/]+/export/$`),
	regexp.MustCompile(`^(GET|POST) /courses/[^/]+/instructor/test-dates/[^/]+/results/$`),
}

// stripTrailingSlash redirects URLs with a trailing slash to the canonical
// no-slash form, except for the routes above, which are registered with a
// trailing slash on purpose (redirecting a POST would drop its method/body).
func stripTrailingSlash(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		p := r.URL.Path
		if p != "/" && strings.HasSuffix(p, "/") {
			key := r.Method + " " + p
			exempt := false
			for _, re := range slashTerminatedRoutes {
				if re.MatchString(key) {
					exempt = true
					break
				}
			}
			if !exempt {
				r.URL.Path = strings.TrimRight(p, "/")
				http.Redirect(w, r, r.URL.String(), http.StatusMovedPermanently)
				return
			}
		}
		next.ServeHTTP(w, r)
	})
}

// parseTemplates parses the base template for use by DefaultRenderer.
// Page templates are cloned from the base and parsed individually per request
// to prevent {{define "content"}} blocks from colliding across pages.
func parseTemplates() (*template.Template, error) {
	funcMap := template.FuncMap{
		"formatDate": func(t time.Time) string {
			return t.Format("02.01.2006")
		},
		"formatDateTime": func(t time.Time) string {
			return t.Format("02.01.2006 15:04")
		},
		"courseRunStatusLabel": func(status string) string {
			labels := map[string]string{
				"active":    "Active",
				"completed": "Completed",
				"demo":      "Demo",
			}
			if l, ok := labels[status]; ok {
				return l
			}
			return status
		},
		"courseRunStatusClass": func(status string) string {
			switch status {
			case "active":
				return "status-green"
			case "completed":
				return "status-passed"
			case "demo":
				return "status-grey"
			default:
				return "status-grey"
			}
		},
		"courseRunStatusBadge": func(status string) template.HTML {
			label := ""
			class := "status-grey"
			switch status {
			case "active":
				label = "Active"
				class = "status-green"
			case "completed":
				label = "Completed"
				class = "status-passed"
			case "demo":
				label = "Demo"
				class = "status-grey"
			}
			return template.HTML(fmt.Sprintf(`<span class="status %s">%s</span>`, class, label))
		},
		"nullStr": func(s *string) string {
			if s == nil {
				return ""
			}
			return *s
		},
		"formatDatePtr": func(t *time.Time) string {
			if t == nil {
				return "—"
			}
			return t.Format("02.01.2006")
		},
		"formatDateTimePtr": func(t *time.Time) string {
			if t == nil {
				return "—"
			}
			return t.Format("02.01.2006 15:04")
		},
		"statusClass": func(status string) string {
			switch status {
			case "COMPLETED", "COMPLETED_LATE", "GREEN":
				return "status-green"
			case "PASSED_ON_TIME", "PASSED_LATE":
				return "status-passed"
			case "IN_PROGRESS":
				return "status-progress"
			case "BEHIND", "YELLOW":
				return "status-yellow"
			case "NOT_STARTED", "OVERDUE", "FAILED":
				return "status-failed"
			case "RED":
				return "status-red"
			case "REGISTERED_NOT_GRADED":
				return "status-registered"
			default:
				return "status-grey"
			}
		},
		"statusLabel": func(status string) string {
			labels := map[string]string{
				"COMPLETED":              "Completed",
				"COMPLETED_LATE":        "Completed (Late)",
				"IN_PROGRESS":           "In Progress",
				"BEHIND":                "Behind",
				"NOT_YET_DUE":           "Not Yet Due",
				"NOT_STARTED":           "Not Started",
				"PASSED_ON_TIME":        "Passed",
				"PASSED_LATE":           "Passed (Late)",
				"FAILED":                "Failed",
				"REGISTERED_NOT_GRADED": "Registered",
				"OVERDUE":               "Overdue",
				"GREEN":                 "On Track",
				"YELLOW":                "At Risk",
				"RED":                   "Behind",
			}
			if l, ok := labels[status]; ok {
				return l
			}
			return status
		},
		"add": func(a, b int) int { return a + b },
		"sub": func(a, b int) int { return a - b },
		"mul": func(a, b int) int { return a * b },
		"pct": func(a, b int) int {
			if b == 0 {
				return 0
			}
			return (a * 100) / b
		},
		"now":        func() time.Time { return time.Now() },
		"isAfterNow": func(t time.Time) bool { return t.After(time.Now()) },
		"isNil":      func(v interface{}) bool { return v == nil },
		"derefBoolPtr": func(b *bool) bool {
			if b == nil {
				return false
			}
			return *b
		},
		"derefIntPtr": func(i *int) int {
			if i == nil {
				return 0
			}
			return *i
		},
		"derefInt64Ptr": func(i *int64) int64 {
			if i == nil {
				return 0
			}
			return *i
		},
		"derefFloatPtr": func(f *float64) float64 {
			if f == nil {
				return 0
			}
			return *f
		},
		"formatScore": func(f *float64) string {
			if f == nil {
				return ""
			}
			s := fmt.Sprintf("%g", *f)
			return s
		},
		"safeURL": func(s string) template.URL {
			return template.URL(s)
		},
		"modelUser": func(u *models.User) *models.User { return u },
		"deref": func(t *time.Time) time.Time {
			if t == nil {
				return time.Time{}
			}
			return *t
		},
		"dict": func(values ...any) map[string]any {
			m := make(map[string]any)
			for i := 0; i+1 < len(values); i += 2 {
				key, _ := values[i].(string)
				m[key] = values[i+1]
			}
			return m
		},
	}

	// Parse only the base layout; page templates are parsed per-request in DefaultRenderer.Render.
	base := template.New("").Funcs(funcMap)
	if _, err := base.ParseFiles("templates/base.html"); err != nil {
		return nil, fmt.Errorf("parse base.html: %w", err)
	}
	return base, nil
}

func getenv(key, fallback string) string {
	v := os.Getenv(key)
	if v == "" {
		return fallback
	}
	return v
}

// activeRunRenderer wraps a TemplateRenderer to populate InstructorActiveRuns
// for pages where the current user is an instructor for the displayed course.
type activeRunRenderer struct {
	wrapped      handlers.TemplateRenderer
	loadActiveFn func(userID int64, courseID int64) []models.CourseRun
}

func wrapRendererWithActiveRuns(w handlers.TemplateRenderer, db *sql.DB) handlers.TemplateRenderer {
	return &activeRunRenderer{
		wrapped: w,
		loadActiveFn: func(userID int64, courseID int64) []models.CourseRun {
			return handlers.LoadInstructorActiveRuns(db, userID, courseID)
		},
	}
}

func (r *activeRunRenderer) Render(w http.ResponseWriter, name string, data handlers.PageData) {
	if data.User != nil && data.CourseUser != nil && data.CourseUser.IsInstructor && data.Course != nil {
		data.InstructorActiveRuns = r.loadActiveFn(data.User.ID, data.Course.ID)
	}
	r.wrapped.Render(w, name, data)
}
