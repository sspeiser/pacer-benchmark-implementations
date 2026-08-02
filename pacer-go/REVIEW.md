# Review of Pacer — Go Rewrite

## Project Summary

Pacer is a course management platform with user accounts, courses, units/learning goals/materials, course runs, test dates/registrations/results, and instructor dashboards. This Go rewrite uses the standard library `net/http`, `database/sql` with `modernc.org/sqlite`, and Go HTML templates (no external web framework). The codebase is organized into `handlers/`, `services/`, `models/`, `db/`, and `templates/`.

---

## Findings

### S-1: Open Redirect Vulnerabilities in `next` Parameter (HIGH)

**Files:** `handlers/auth.go:62-65`, `handlers/legal.go:72-74`

After login and after privacy consent, the application redirects to a user-controlled `next` value without validating it stays within the same origin. An attacker can craft a URL like `/accounts/login?next=https://evil.com/phish` — after the user authenticates, they are redirected to the attacker's site, which could be used for phishing or credential harvesting.

```go
// auth.go:62-65 — only blocks empty and self-referencing values
next := r.URL.Query().Get("next")
if next == "" || next == "/accounts/login" {
    next = "/courses/"
}
http.Redirect(w, r, next, http.StatusFound)
```

The same pattern appears in `ConsentPost` (`legal.go:72-74`) using `r.FormValue("next")`.

**Fix:** Validate that `next` starts with `/` and does not contain `//` (which would be interpreted as a protocol-relative URL), or use an allowlist of permitted paths.

---

### S-2: Missing CSRF Protection on State-Changing POST Endpoints (HIGH)

**Files:** `handlers/auth.go`, `handlers/courses.go`, `handlers/legal.go`, `handlers/instructor.go`

The application uses signed, HttpOnly cookies for session management but provides **no CSRF tokens**. Every POST handler that performs state-changing operations is vulnerable to cross-site request forgery:

- Login (`LoginPost`) — though this is less impactful
- Logout (`LogoutGet`/`LogoutPost`) — GET-based logout at `/accounts/logout` is itself a CSRF vector
- Course run enrollment (`EnrollCourseRun`)
- Test registration/unregistration (`RegisterTest`, `UnregisterTest`)
- Privacy consent (`ConsentPost`)
- Instructor operations (approve requests, manage participants)

The `SameSite=Lax` attribute on cookies mitigates some risk but is not a complete CSRF defense — it does not protect POST requests from same-site contexts (embedded iframes) or all browser configurations.

**Fix:** Implement per-request CSRF tokens stored in the session and validated on every POST request, or use the `double-submit cookie` pattern as a lightweight alternative.

---

### S-3: Open Redirect via External Material Link (MEDIUM)

**Files:** `handlers/courses.go:454-456`

The `MaterialClick` handler redirects users to whatever URL is stored in the `link` field of materials without validation. An instructor who uploads a malicious material link could redirect participants to an external phishing site after logging their click activity — combining social engineering with data exfiltration.

```go
if material.Link != "" {
    http.Redirect(w, r, material.Link, http.StatusFound)
}
```

While instructors are trusted users, this is still a vector for abuse (e.g., an instructor account compromised by another attack). External redirects should use an intermediary page or at minimum validate the URL scheme and log a warning for external domains.

---

### S-4: Instructor ID Nullable Column Not Handled in Query (MEDIUM)

**Files:** `handlers/instructor.go:625-630`, `db/schema.sql:97`

The `course_runs.instructor_id` column is nullable (`REFERENCES users(id)` without `NOT NULL`). When scanning course run rows, the code scans `instructor_id` directly into `int64` rather than `sql.NullInt64`:

```go
// instructor.go — scans cr.InstructorID which is *int64 on the model
&item.Run.InstructorID,  // this will error when the column is NULL in SQLite
```

SQLite returns a NULL value for this column on course runs without an assigned instructor. Scanning NULL into a non-nullable Go type causes `sql: conversions` errors, making those course runs invisible to the instructor dashboard.

The model type uses `*int64` (`models/CourseRun.InstructorID *int64`), but the query scans into it directly — if the column is NULL, the driver should handle the pointer nil assignment, but behavior varies across drivers. This is a latent runtime error on real data with demo or unassigned runs.

---

### S-5: Race Condition in Unit Detail Auto-Start (LOW-MEDIUM)

**Files:** `handlers/courses.go:304-317`

The `UnitDetail` handler performs a read-then-write pattern to auto-start unit progress:

```go
err = db.QueryRow(`SELECT ... FROM unit_progress WHERE user_id = ? AND unit_id = ?`, ...)
if err == sql.ErrNoRows {
    db.Exec(`INSERT INTO unit_progress ...`)
} else if err == nil && up.StartedAt == nil {
    db.Exec(`UPDATE unit_progress SET started_at = ? ...`)
}
```

Two concurrent requests (e.g., user clicking a link and an automated page load) for the same unit could both read "not found" and both attempt an INSERT, triggering a UNIQUE constraint violation. The `db.Exec` error is also silently ignored — no `if err != nil` check on the result. Error suppression here hides potential data corruption.

**Fix:** Use `INSERT OR IGNORE INTO unit_progress ...` with a subsequent check, or wrap in a transaction with `BEGIN IMMEDIATE`.

---

### S-6: Login Bypass Check Ignores DB Errors (MEDIUM)

**Files:** `handlers/auth.go:16-18`

```go
if _, ok := GetSessionUser(r, db); ok {
    http.Redirect(w, r, "/courses/", http.StatusFound)
    return
}
```

The `LoginPage` correctly uses the session check — but it treats a DB error during user lookup identically to "not logged in". If the database is unreachable, the login page renders normally, which is acceptable. However, inside `GetSessionUser`, a DB error returns `nil, false`, making the caller proceed to show the login form when the session might actually be valid. This is not exploitable but degrades reliability during transient failures.

---

### S-7: Information Disclosure via Error Path in Auth (LOW)

**Files:** `handlers/auth.go:49`

```go
if err != nil || !user.IsActive {
    SetFlash(w, FlashMessage{Type: "error", Message: "Invalid email or password."})
```

Both "user not found" and "user inactive" produce the same generic message — which is good for security. However, `bcrypt.CompareHashAndPassword` is only called when `err == nil && user.IsActive`, so timing differences between the two branches (DB query vs. bcrypt hashing) could theoretically leak whether a valid user was found. In practice, the DB lookup dominates and this is informational only.

---

### S-8: X-Forwarded-For Used Blindly for Consent IP Logging (LOW)

**Files:** `handlers/legal.go:54-56`

```go
ip := r.RemoteAddr
if xff := r.Header.Get("X-Forwarded-For"); xff != "" {
    ip = xff
}
```

The code accepts any non-empty `X-Forwarded-For` header over the actual remote address. A user can set this header to arbitrary values, making consent records unreliable for audit purposes. In production behind a reverse proxy this is correct; in dev mode it stores spoofed IPs.

---

### S-9: Duplicate Logout Handlers (Code Quality)

**Files:** `handlers/auth.go:71-86`

`LogoutGet` and `LogoutPost` are identical implementations. GET-based logout (`LogoutGet`) is inherently a CSRF vector — any image load or link click on a malicious page can log the user out. Having both handlers registered at `/accounts/logout` (GET and POST routes in `main.go:85-86`) doubles the attack surface.

**Recommendation:** Keep only the POST handler and change logout links to use a small auto-submit form, or accept GET logout but document it as intentionally CSRF-vulnerable for convenience.

---

### S-10: Missing Error Handling on DB Operations Throughout (Code Quality)

Multiple handlers silently ignore errors from `db.Exec` calls:
- `courses.go:311-316` — UnitDetail auto-start INSERT/UPDATE errors ignored
- `courses.go:418` — MarkGoal INSERT error not checked (relies on UNIQUE constraint via `INSERT OR IGNORE`)
- `instructor.go` — Several activity log calls that may fail silently

The `LogActivity` service (`services/activity.go:31-33`) catches and logs errors, which is reasonable for audit logging. But user-facing write operations should return errors to the caller.

---

### S-11: Phantom Weeks Calculation May Undercount (Logic)

**Files:** `services/progress.go:147-151`

```go
if len(runs) < numRequired && len(runs) > 0 {
    missingRuns := numRequired - len(runs)
    effectiveWeeksOfFirstRun := runs[0].Weeks - len(runs[0].ExcludedWeeks)
    phantomWeeks = missingRuns * effectiveWeeksOfFirstRun
}
```

When a user is enrolled in fewer runs than required by their pace, the code estimates phantom weeks using only the first run's effective week count. This ignores that runs may have different week counts or different excluded weeks. The estimate is used to spread unit due dates proportionally — if the first run has significantly more or fewer effective weeks than subsequent runs, due dates will be miscalculated.

---

### S-12: `verifyValue` Timing Attack Surface (Theoretical)

**Files:** `handlers/context.go:97-100`

```go
func verifyValue(value, sig string) bool {
    expected := signValue(val)
    return hmac.Equal([]byte(expected), []byte(sig))
}
```

This correctly uses `hmac.Equal` for constant-time comparison — no issue here. Documented as a positive finding.

---

## Architecture Observations

1. **No CSRF framework:** The standard library provides no built-in CSRF protection. Consider adding `golang.org/x/csrf` or implementing double-submit cookies.

2. **Global DB pointer (`db.DB`):** The package-level variable simplifies the code but makes testing difficult and couples all handlers to a single connection pool. Dependency injection would improve testability.

3. **Template rendering strategy:** Cloning base templates per-render prevents define collisions. This is correct but expensive — for high-traffic use, consider pre-compiling all templates at startup.

4. **Migration safety:** The migration functions in `db/open.go` use `SELECT` to check for existing data before running migrations — safe for re-entry, which is good for a development server that restarts frequently.

5. **No rate limiting:** Login, password reset, and consent endpoints have no rate limits, making them susceptible to brute-force attacks against weak passwords.

---

## Priority Summary

| ID | Severity | Type |
|----|----------|------|
| S-1 | HIGH | Open Redirect (Auth + Consent) |
| S-2 | HIGH | Missing CSRF Protection |
| S-3 | MEDIUM | Open Redirect via Material Link |
| S-4 | MEDIUM | Nullable Instructor ID Query Error |
| S-5 | LOW-MED | Race Condition + Silent Errors |
| S-6 | MEDIUM | DB Error Masking in Session Check |
| S-7 | LOW | Auth Timing Information |
| S-8 | LOW | Spoofable X-Forwarded-For |
| S-9 | LOW | Duplicate Logout Handlers (CSRF surface) |
| S-10 | LOW | Silent DB Errors |
| S-11 | LOW | Phantom Weeks Undercount |
