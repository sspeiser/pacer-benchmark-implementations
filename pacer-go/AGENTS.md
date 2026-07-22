# AGENTS.md — pacer-go

Pacer (Go) is a Go web application using the standard library (`net/http`, `html/template`) and SQLite for course management and participant progress tracking.

## Technology Stack

- **Language**: Go 1.22+
- **Web**: `net/http` (standard library, Go 1.22 path parameters)
- **Templates**: `html/template` (standard library)
- **Database**: SQLite via `modernc.org/sqlite` (pure Go, no CGO)
- **Auth**: HMAC-SHA256 signed session cookies
- **Passwords**: bcrypt via `golang.org/x/crypto`

## Essential Commands

```bash
go run .                    # Dev server (port 8080)
go build -o pacer .         # Build binary
go test ./...               # Run tests
go vet ./...                # Vet code
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_PATH` | `pacer.db` | SQLite file path |
| `SESSION_SECRET` | dev fallback | HMAC key (required in prod) |
| `PORT` | `8080` | HTTP listen port |

## Validation Checklist

Before committing, all three must pass:

```bash
go vet ./...
go build ./...
go test ./...
```

## Project Structure

```
pacer-go/
├── main.go           # Entry point, routing, middleware registration
├── db/
│   ├── db.go         # DB open, PRAGMA setup, schema init
│   └── schema.sql    # All CREATE TABLE statements
├── handlers/
│   ├── auth.go       # Login, logout, profile
│   ├── context.go    # Session helpers, flash cookie, render helper
│   ├── courses.go    # Participant-facing handlers
│   ├── instructor.go # Instructor-only handlers
│   └── legal.go      # Privacy/impressum
├── services/
│   ├── progress.go   # ProgressCalculator (schedule, unit/test statuses)
│   └── activity.go   # LogActivity
├── models/
│   └── models.go     # Go structs for each DB table
├── templates/        # html/template files
└── static/css/       # Shared stylesheet
```

## Key Patterns

### Thin Handlers

Handlers load data, call the service layer, and render a template. No business logic in handlers.

```go
func (h *Handlers) courseDetail(w http.ResponseWriter, r *http.Request) {
    slug := r.PathValue("slug")
    user := h.sessionUser(r)
    course, err := h.db.GetCourseBySlug(r.Context(), slug)
    if err != nil {
        http.NotFound(w, r)
        return
    }
    statuses := h.progress.GetStatuses(r.Context(), course, user)
    h.render(w, "courses/detail.html", map[string]any{
        "Course":   course,
        "Statuses": statuses,
        "Flash":    h.popFlash(w, r),
    })
}
```

### POST-Redirect-GET

All mutations redirect after success. Flash messages are stored in a signed cookie and consumed on the next render.

```go
func (h *Handlers) enroll(w http.ResponseWriter, r *http.Request) {
    slug := r.PathValue("slug")
    // ... do work ...
    h.setFlash(w, "Enrolled successfully.")
    http.Redirect(w, r, "/courses/"+slug+"/", http.StatusSeeOther)
}
```

### Raw SQL Queries

Queries live in `db/` helper methods. Use `QueryRowContext`/`QueryContext` and scan into model structs. Never put SQL in handlers.

```go
func (db *DB) GetCourseBySlug(ctx context.Context, slug string) (*models.Course, error) {
    var c models.Course
    err := db.QueryRowContext(ctx, `
        SELECT id, slug, title, description FROM courses WHERE slug = ?
    `, slug).Scan(&c.ID, &c.Slug, &c.Title, &c.Description)
    if err != nil {
        return nil, err
    }
    return &c, nil
}
```

### Templates

Templates are parsed once at startup. Use `define`/`template` blocks extending a base layout.

```html
{{template "base.html" .}}
{{define "content"}}
<h1>{{.Course.Title}}</h1>
{{if .Flash}}<div class="flash">{{.Flash}}</div>{{end}}
{{end}}
```

## Domain: Unit States

| Status         | CSS Class       | Condition                                      |
|----------------|-----------------|------------------------------------------------|
| Not yet due    | `status-grey`   | Due date is in the future, not started         |
| Overdue        | `status-red`    | Due date passed, not started                   |
| Behind         | `status-yellow` | Due date passed, started but not finished      |
| In progress    | `status-blue`   | Started, due date not yet passed               |
| Completed      | `status-green`  | Finished (on time or late)                     |

## Domain: Test States

| Status          | CSS Class        | Condition                                      |
|-----------------|------------------|------------------------------------------------|
| Not yet due     | `status-grey`    | Due date in future, not registered             |
| Overdue         | `status-red`     | Due date passed, not registered                |
| Registered      | `status-pending` | Registered, no result yet                      |
| Passed          | `status-passed`  | Test passed                                    |
| Failed          | `status-red`     | Test failed                                    |

## Domain: Participant Overview Status

| Status   | CSS Class      | Condition                                      |
|----------|----------------|------------------------------------------------|
| On track | `status-green` | Default state                                  |
| Behind   | `status-yellow`| 2+ units overdue OR 1+ test overdue            |
| At risk  | `status-red`   | 4+ units overdue OR 2+ tests overdue           |

## Domain: Scheduling Algorithm

Due week for unit i (0-indexed), N total units, T effective weeks:
- Sprint/Normal: `floor(i * T / N) + 1`
- Marathon: `ceil((i+1) * T / N)`

Effective weeks = total calendar weeks across enrolled course runs, minus excluded weeks. Due date = 23:59:59 Sunday of that week, Europe/Berlin timezone. Week numbers in `excluded_weeks` are 1-indexed.

## Default Constants

- Sprint pace: 1 course run
- Normal pace: 2 course runs
- Marathon pace: 3 course runs
- Course run: 12 weeks, 6 test dates, no excluded weeks by default
- Standard course: 24 units, 6 tests

## Change Guidelines

- Make minimal, focused changes. Do not refactor unless asked.
- Match the style of surrounding code.
- No new dependencies without asking.
- No abstractions for one-time operations.
- No error handling for scenarios that can't happen.
- Login uses email address (not username).
- SQLite foreign keys are enabled via PRAGMA on every connection — do not bypass.
- Material/category choices stored UPPERCASE: `REQUIRED`, `OPTIONAL`, `VIDEO`, etc.
- `excluded_weeks` is stored as a JSON string in the DB; parse/serialize explicitly.

## The end-to-end suite depends on these markup hooks — do not rename them

The e2e suite drives this application through a real browser, and it finds things
by their structure. That structure is therefore a contract, not an implementation
detail. Change the behaviour freely; change these names and the suite goes blind:

| Hook | Used for |
|---|---|
| `form[action*="/enroll/"]`, `form[action*="/register"]`, `form[action*="/unregister/"]`, `form[action*="/logout"]`, `form[action*="/legal/consent"]` | the suite locates an action by the URL its form posts to |
| `select[name="test_id"]`, `input[type="email"]`, `input[type="password"]`, `input[type="number"]`, `input[type="checkbox"][name="consent"]` | form fields, located by name or type |
| `.status-passed`, `.status-registered`, `.status-green`, `.status-completed` | status badges |
| `.card`, `.alert`, `.messages` | containers and user-facing messages |

You are free to restyle, re-lay-out and rewrite these views. Keep the hooks.

This is a real constraint and worth being honest about: it means the suite pins
part of the page structure, not only the behaviour. Adding new markup is fine.
Renaming or removing the above is not — it will fail tests that have nothing to do
with what you changed.
