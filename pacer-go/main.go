package main

import (
	"database/sql"
	"fmt"
	"html/template"
	"log"
	"net/http"
	"os"
	"reflect"
	"regexp"
	"strconv"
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

	// Router
	mux := http.NewServeMux()

	// Static files
	mux.Handle("GET /static/", http.StripPrefix("/static/", http.FileServer(http.Dir("static"))))

	// Root redirect
	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "/courses/", http.StatusFound)
	})

	// Auth routes (no auth middleware)
	mux.HandleFunc("GET /accounts/login", handlers.LoginPage(database, renderer))
	mux.HandleFunc("POST /accounts/login", handlers.LoginPost(database, renderer))
	mux.HandleFunc("GET /logout", handlers.LogoutGet(database))
	mux.HandleFunc("POST /logout", handlers.LogoutPost(database))

	// Legal routes (no auth required for viewing)
	mux.HandleFunc("GET /legal/privacy", handlers.PrivacyPage(database, renderer))
	mux.HandleFunc("GET /legal/impressum", handlers.ImpressumPage(database, renderer))
	mux.HandleFunc("POST /legal/consent", handlers.ConsentPost(database))

	// Protected routes (auth + privacy consent required)
	mux.HandleFunc("GET /accounts/profile", handlers.ProfilePage(database, renderer))
	mux.HandleFunc("GET /courses/", handlers.CourseList(database, renderer))

	// Course participant routes
	mux.HandleFunc("GET /courses/{slug}", handlers.CourseOverview(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/request-access", handlers.RequestAccessGet(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/request-access", handlers.RequestAccess(database))
	mux.HandleFunc("GET /courses/{slug}/units", handlers.CourseUnits(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/units/{n}", handlers.UnitDetail(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/units/{n}/complete", handlers.CompleteUnit(database))
	mux.HandleFunc("POST /courses/{slug}/units/{n}/goals/{goalID}/mark/", handlers.MarkGoal(database))
	mux.HandleFunc("POST /courses/{slug}/units/{n}/materials/{materialID}/click/", handlers.MaterialClick(database))
	mux.HandleFunc("GET /courses/{slug}/tests", handlers.CourseTests(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/tests/enroll/", handlers.EnrollCourseRun(database))
	mux.HandleFunc("POST /courses/{slug}/tests/unenroll/{enrollmentID}/", handlers.UnenrollCourseRun(database))
	mux.HandleFunc("POST /courses/{slug}/tests/register", handlers.RegisterTest(database))
	mux.HandleFunc("POST /courses/{slug}/tests/unregister/{registrationID}/", handlers.UnregisterTest(database))
	mux.HandleFunc("GET /courses/{slug}/help", handlers.HelpPage(database, renderer))

	// Instructor routes
	mux.HandleFunc("GET /courses/{slug}/instructor", handlers.InstructorDashboard(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/overview", handlers.InstructorOverview(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/requests", handlers.ManageAccessRequests(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/requests/{id}/approve", handlers.ApproveAccessRequest(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/requests/{id}/reject", handlers.RejectAccessRequest(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/participants", handlers.ManageParticipants(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/participants/{id}/remove/", handlers.RemoveParticipant(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/participants/{id}/change-pace", handlers.ChangeParticipantPace(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/participants/{id}/detail", handlers.StudentDetail(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns", handlers.CourseRunList(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/new", handlers.CourseRunCreateForm(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/new", handlers.CourseRunCreatePost(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/edit", handlers.CourseRunUpdateForm(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/edit", handlers.CourseRunUpdatePost(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/overview", handlers.CourseRunOverview(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/enrollments", handlers.CourseRunEnrollments(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/enrollments/enroll", handlers.RunEnrollPost(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/enrollments/{userID}/remove", handlers.RunRemovePost(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/enrollments/{userID}/move", handlers.RunMovePost(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/testdates", handlers.CourseRunTestDates(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/schedule", handlers.CourseRunSchedule(database, renderer))
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/{id}/create-test-dates", handlers.CreateTestDatesForm(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/{id}/create-test-dates", handlers.CreateTestDatesPost(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/test-dates/{id}/export/", handlers.ExportTestDateCSV(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/test-dates/{id}/results/", handlers.RecordTestResultsForm(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/test-dates/{id}/results/", handlers.RecordTestResultsPost(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/test-dates/{id}/add-participant/", handlers.AddTestRegistration(database))
	mux.HandleFunc("POST /courses/{slug}/instructor/test-dates/{id}/change-test/", handlers.ChangeRegistrationTest(database))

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
// slashHandledRoutes lists the routes that are intentionally registered
// with a literal trailing slash (matching Django's URLs). These must be
// left untouched (a redirect would still work, but in-place matching is
// cleaner), keyed as "/method /path?/".
var slashHandledRoutes = []*regexp.Regexp{
	regexp.MustCompile(`^GET /courses/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/units/[^/]+/goals/[^/]+/mark/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/units/[^/]+/materials/[^/]+/click/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/enroll/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/unenroll/[^/]+/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/unregister/[^/]+/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/participants/[^/]+/remove/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/test-dates/[^/]+/export/$`),
	regexp.MustCompile(`^(GET|POST) /courses/[^/]+/instructor/test-dates/[^/]+/results/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/test-dates/[^/]+/add-participant/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/test-dates/[^/]+/change-test/$`),
}

// slashRewrittenRoutes lists routes registered without a trailing slash
// that must additionally be reachable with one (Django-style URLs, where
// trailing slashes are the convention for views, e.g.
// /courses/<slug>/instructor/courseruns/new/). Requests to these
// slash-terminated paths are rewritten in place — not redirected — so
// POST bodies are preserved.
var slashRewrittenRoutes = []*regexp.Regexp{
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/courseruns/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/participants/[^/]+/detail/$`),
	regexp.MustCompile(`^(GET|POST) /courses/[^/]+/instructor/courseruns/new/$`),
	regexp.MustCompile(`^(GET|POST) /courses/[^/]+/instructor/courseruns/[^/]+/edit/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/courseruns/[^/]+/overview/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/courseruns/[^/]+/enrollments/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/courseruns/[^/]+/enrollments/enroll/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/courseruns/[^/]+/enrollments/[^/]+/remove/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/courseruns/[^/]+/enrollments/[^/]+/move/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/courseruns/[^/]+/testdates/$`),
	regexp.MustCompile(`^GET /courses/[^/]+/instructor/courseruns/[^/]+/schedule/$`),
	regexp.MustCompile(`^(GET|POST) /courses/[^/]+/instructor/courseruns/[^/]+/create-test-dates/$`),
}

// stripTrailingSlash rewrites slash-terminated URLs to their canonical form.
// Routes registered with a trailing slash (slashHandledRoutes) are matched
// directly; routes in slashRewrittenRoutes are rewritten in place so that a
// POST is not turned into a redirect; everything else gets a 301.
func stripTrailingSlash(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		p := r.URL.Path
		if p != "/" && strings.HasSuffix(p, "/") {
			key := r.Method + " " + p
			handled := false
			for _, re := range slashHandledRoutes {
				if re.MatchString(key) {
					handled = true
					break
				}
			}
			if handled {
				next.ServeHTTP(w, r)
				return
			}
			rewritable := false
			for _, re := range slashRewrittenRoutes {
				if re.MatchString(key) {
					rewritable = true
					break
				}
			}
			if !rewritable {
				r.URL.Path = strings.TrimRight(p, "/")
				http.Redirect(w, r, r.URL.String(), http.StatusMovedPermanently)
				return
			}
			r.URL.Path = strings.TrimRight(p, "/")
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
				"COMPLETED":             "Completed",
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
		"runStatusLabel": func(status string) string {
			switch strings.ToUpper(strings.TrimSpace(status)) {
			case "ACTIVE":
				return "Active"
			case "COMPLETED":
				return "Completed"
			case "DEMO":
				return "Demo"
			default:
				return status
			}
		},
		"runBadgeClass": func(status string) string {
			switch strings.ToUpper(strings.TrimSpace(status)) {
			case "ACTIVE":
				return "status-progress"
			case "COMPLETED":
				return "status-completed"
			case "DEMO":
				return "status-grey"
			default:
				return ""
			}
		},
		"derefString": func(s *string) string {
			if s == nil {
				return ""
			}
			return *s
		},
		"derefInt64Ptr": func(i *int64) int64 {
			if i == nil {
				return 0
			}
			return *i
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
		"isNil": func(v any) bool {
			if v == nil {
				return true
			}
			rv := reflect.ValueOf(v)
			switch rv.Kind() {
			case reflect.Ptr, reflect.Slice, reflect.Map, reflect.Chan,
				reflect.Func, reflect.Interface, reflect.UnsafePointer:
				return rv.IsNil()
			}
			return false
		},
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
		"derefFloatPtr": func(f *float64) string {
			if f == nil {
				return ""
			}
			return strconv.FormatFloat(*f, 'f', -1, 64)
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
