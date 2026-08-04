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

	_ "modernc.org/sqlite"
)

func main() {
	dbPath := getenv("DATABASE_PATH", "pacer.db")
	port := getenv("PORT", "8080")

	database, err := db.Open(dbPath)
	if err != nil {
		log.Fatalf("database: %v", err)
	}
	defer database.Close()

	tmpl, err := parseTemplates()
	if err != nil {
		log.Fatalf("templates: %v", err)
	}
	renderer := handlers.NewRenderer(tmpl)

	mux := http.NewServeMux()

	mux.Handle("GET /static/", http.StripPrefix("/static/", http.FileServer(http.Dir("static"))))
	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "/courses/", http.StatusFound)
	})

	// Auth routes
	mux.HandleFunc("GET /accounts/login", handlers.LoginPage(database, renderer))
	mux.HandleFunc("POST /accounts/login", handlers.LoginPost(database, renderer))
	mux.HandleFunc("GET /logout", handlers.LogoutGet(database))
	mux.HandleFunc("POST /logout", handlers.LogoutPost(database))

	// Legal routes
	mux.HandleFunc("GET /legal/privacy", handlers.PrivacyPage(database, renderer))
	mux.HandleFunc("GET /legal/impressum", handlers.ImpressumPage(database, renderer))
	mux.HandleFunc("POST /legal/consent", handlers.ConsentPost(database))

	// Protected routes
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

	// Course run routes - using the spec URLs but handling conflicts via path matching in handlers
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/", handlers.ManageCourseRuns(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/courseruns/new", handlers.CourseRunCreatePost(database))

	// For edit/schedule routes, we need to use a single handler that dispatches based on path
	// This is because Go's ServeMux can't distinguish between {id} and literal "new" or "edit"
	http.HandleFunc("/courses/", func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		
		// Parse the remaining path to determine what action to take
		path := strings.TrimPrefix(r.URL.Path, "/courses/"+slug+"/instructor/")
		
		if path == "courseruns" || strings.HasPrefix(path, "courseruns/") {
			courseRunHandler(database, renderer, slug, w, r)
			return
		}
		
		http.NotFound(w, r)
	})

	// Test date routes for individual test dates (no conflicts with "new")
	mux.HandleFunc("GET /courses/{slug}/instructor/test-dates/{id}/export/", handlers.ExportTestDateCSV(database))
	mux.HandleFunc("GET /courses/{slug}/instructor/test-dates/{id}/results/", handlers.RecordTestResultsForm(database, renderer))
	mux.HandleFunc("POST /courses/{slug}/instructor/test-dates/{id}/results/", handlers.RecordTestResultsPost(database))

	chain := stripTrailingSlash(privacyConsentMiddleware(database, authMiddleware(database, mux)))

	log.Printf("Starting Pacer on :%s", port)
	if err := http.ListenAndServe(":"+port, chain); err != nil {
		log.Fatalf("server: %v", err)
	}
}

// courseRunHandler dispatches to appropriate handlers based on URL path
func courseRunHandler(database *sql.DB, renderer handlers.TemplateRenderer, slug string, w http.ResponseWriter, r *http.Request) {
	path := strings.TrimPrefix(r.URL.Path, "/courses/"+slug+"/instructor/courseruns")
	
	switch {
	case path == "" || path == "/":
		handlers.ManageCourseRuns(database, renderer)(w, r)
	case path == "/new" || path == "/new/":
		if r.Method == "POST" {
			handlers.CourseRunCreatePost(database)(w, r)
		} else {
			handlers.CourseRunCreate(database, renderer)(w, r)
		}
	default:
		http.NotFound(w, r)
	}
}

func authMiddleware(database *sql.DB, next http.Handler) http.Handler {
	exemptPrefixes := []string{"/accounts/", "/logout", "/legal/", "/static/"}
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

		r = handlers.WithUser(r, user)
		next.ServeHTTP(w, r)
	})
}

func privacyConsentMiddleware(database *sql.DB, next http.Handler) http.Handler {
	exemptPrefixes := []string{"/accounts/", "/logout", "/legal/", "/static/"}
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

var slashTerminatedRoutes = []*regexp.Regexp{
	regexp.MustCompile(`^GET /courses/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/units/[^/]+/goals/[^/]+/mark/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/units/[^/]+/materials/[^/]+/click/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/enroll/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/unenroll/[^/]+/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/tests/unregister/[^/]+/$`),
	regexp.MustCompile(`^POST /courses/[^/]+/instructor/participants/[^/]+/remove/$`),
}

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

func parseTemplates() (*template.Template, error) {
	funcMap := template.FuncMap{
		"formatDate": func(t time.Time) string { return t.Format("02.01.2006") },
		"formatDateTime": func(t time.Time) string { return t.Format("02.01.2006 15:04") },
		"isNil": func(v interface{}) bool { return v == nil },
	}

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
