package handlers

import (
	"database/sql"
	"net/http"
)

// PrivacyPage renders the privacy policy page.
func PrivacyPage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, _ := GetSessionUser(r, db)
		flash := ConsumeFlash(w, r)

		hasConsent := false
		if user != nil {
			err := db.QueryRow(`SELECT id FROM privacy_consents WHERE user_id = ?`, user.ID).Scan(new(int64))
			hasConsent = err == nil
		}

		tmpl.Render(w, "legal/privacy.html", PageData{
			User:      user,
			Flash:     flash,
			ActiveTab: "privacy",
			Data: map[string]any{
				"HasConsent": hasConsent,
			},
		})
	}
}

// ImpressumPage renders the legal notice page.
func ImpressumPage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, _ := GetSessionUser(r, db)
		flash := ConsumeFlash(w, r)
		tmpl.Render(w, "legal/impressum.html", PageData{
			User:      user,
			Flash:     flash,
			ActiveTab: "impressum",
		})
	}
}

// ConsentPost saves the user's privacy consent and redirects back.
func ConsentPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := GetSessionUser(r, db)
		if !ok {
			http.Redirect(w, r, "/accounts/login", http.StatusFound)
			return
		}

		ip := r.RemoteAddr
		if xff := r.Header.Get("X-Forwarded-For"); xff != "" {
			ip = xff
		}

		_, err := db.Exec(`
			INSERT INTO privacy_consents (user_id, policy_version, ip_address)
			VALUES (?, '2026-03-v1', ?)
			ON CONFLICT(user_id) DO UPDATE SET
				consent_given_at = CURRENT_TIMESTAMP,
				policy_version = '2026-03-v1',
				ip_address = excluded.ip_address`,
			user.ID, ip,
		)
		if err != nil {
			http.Error(w, "error saving consent", http.StatusInternalServerError)
			return
		}

		next := r.FormValue("next")
		if next == "" {
			next = "/courses/"
		}
		SetFlash(w, FlashMessage{Type: "success", Message: "Privacy consent recorded. Thank you."})
		http.Redirect(w, r, next, http.StatusFound)
	}
}
