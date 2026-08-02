package handlers

import (
	"database/sql"
	"net/http"
	"time"

	"golang.org/x/crypto/bcrypt"
	"pacer/models"
)

// LoginPage renders the login form.
func LoginPage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		// If already logged in, redirect to courses
		if _, ok := GetSessionUser(r, db); ok {
			http.Redirect(w, r, "/courses/", http.StatusFound)
			return
		}

		flash := ConsumeFlash(w, r)
		tmpl.Render(w, "accounts/login.html", PageData{
			Flash:     flash,
			ActiveTab: "login",
		})
	}
}

// LoginPost handles login form submission.
func LoginPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		email := r.FormValue("email")
		password := r.FormValue("password")

		var user models.User
		err := db.QueryRow(`
			SELECT id, email, username, password, first_name, last_name,
			       is_staff, is_superuser, is_active, date_joined
			FROM users WHERE email = ?`, email).Scan(
			&user.ID, &user.Email, &user.Username, &user.Password,
			&user.FirstName, &user.LastName, &user.IsStaff, &user.IsSuperuser,
			&user.IsActive, &user.DateJoined,
		)
		if err != nil || !user.IsActive {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid email or password."})
			http.Redirect(w, r, "/accounts/login", http.StatusFound)
			return
		}

		if err := bcrypt.CompareHashAndPassword([]byte(user.Password), []byte(password)); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid email or password."})
			http.Redirect(w, r, "/accounts/login", http.StatusFound)
			return
		}

		SetSession(w, user.ID)
		next := ValidateNext(r.URL.Query().Get("next"))
		if next == "/accounts/login" || next == "/accounts/register" {
			next = "/courses/"
		}
		http.Redirect(w, r, next, http.StatusFound)
	}
}

// LogoutGet ends the user session via a GET request (for link-based logout).
func LogoutGet(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		ClearSession(w)
		SetFlash(w, FlashMessage{Type: "success", Message: "You have been logged out."})
		http.Redirect(w, r, "/accounts/login", http.StatusFound)
	}
}

// LogoutPost ends the user session.
func LogoutPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		ClearSession(w)
		SetFlash(w, FlashMessage{Type: "success", Message: "You have been logged out."})
		http.Redirect(w, r, "/accounts/login", http.StatusFound)
	}
}

// ProfilePage shows the user's profile and privacy consent status.
func ProfilePage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)

		var consentGivenAt *time.Time
		var policyVersion string
		err := db.QueryRow(`SELECT consent_given_at, policy_version FROM privacy_consents WHERE user_id = ?`, user.ID).
			Scan(&consentGivenAt, &policyVersion)
		hasConsent := err == nil

		flash := ConsumeFlash(w, r)
		tmpl.Render(w, "accounts/profile.html", PageData{
			User:      user,
			Flash:     flash,
			ActiveTab: "profile",
			Data: map[string]any{
				"HasConsent":     hasConsent,
				"ConsentGivenAt": consentGivenAt,
				"PolicyVersion":  policyVersion,
			},
		})
	}
}
