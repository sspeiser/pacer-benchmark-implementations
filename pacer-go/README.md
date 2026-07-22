# Pacer — Go Implementation

Course management system implemented in Go 1.22+ using the standard library.

## Quick Start

```bash
go run .
```

Open http://localhost:8080

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_PATH` | `pacer.db` | SQLite database file |
| `SESSION_SECRET` | dev fallback | HMAC key for session cookies |
| `PORT` | `8080` | HTTP listen port |

## Tech Stack

- **Go 1.22+** — `net/http` with path parameters, `html/template`
- **modernc.org/sqlite** — pure Go SQLite (no CGO)
- **golang.org/x/crypto/bcrypt** — password hashing
- **HMAC-SHA256 signed cookies** — session management

## Build

```bash
go build -o pacer .
./pacer
```

## Project Layout

```
pacer-go/
├── main.go                 # Server setup, routing, middleware
├── db/
│   ├── db.go               # DB open, pragmas, schema init
│   └── schema.sql          # All CREATE TABLE statements
├── handlers/
│   ├── auth.go             # Login, logout, profile
│   ├── context.go          # Session, flash, helpers
│   ├── courses.go          # Participant course handlers
│   ├── instructor.go       # Instructor-only handlers
│   └── legal.go            # Privacy/impressum pages
├── services/
│   ├── progress.go         # ProgressCalculator (schedules, statuses)
│   └── activity.go         # LogActivity function
├── models/
│   └── models.go           # Go structs for each DB table
├── templates/              # html/template files
└── static/css/app.css      # Application stylesheet
```

## One of Four Implementations

This is one of four equivalent implementations of Pacer used to study LLM code maintenance across stacks:
- **Django** (Python)
- **Go** ← this one
- **Java** (Spring Boot)
- **TypeScript/Next.js**

All implementations share the same database schema and feature set.
