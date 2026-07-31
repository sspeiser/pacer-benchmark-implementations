# CLAUDE.md — pacer-java

Pacer is a Spring Boot 3.3 (Java 21) course management system with SQLite, Spring Security, and Thymeleaf.

## Essential Commands

```bash
./mvnw spring-boot:run          # Dev server (http://localhost:8080)
./mvnw package                  # Build JAR → target/pacer-0.1.0.jar
./mvnw test                     # Run tests
./mvnw compile                  # Quick compile check
```

SQLite database file: `pacer.db` (created at runtime from `data.sql`).

## Routing Map

All paths are relative to the app root (`/`).

| Pattern | Controller | Fragment | Description |
|---|---|---|---|
| `/` | `HomeController` | home → redirect /courses/ | Redirects to course list |
| `/accounts/login` | `AccountController` | login form | BCrypt, email-based auth |
| `/accounts/profile` | `AccountController` | profile page | Shows current user info |
| `/logout` (GET) | Spring Security | — | Logs out, invalidates session |
| `/courses/` | `CourseController` | course_list | All courses the user can see |
| `/courses/{slug}` | `CourseController` | course_overview | Participant home page; access gate |
| `/courses/{slug}/request-access` | `CourseController` | request_access | Submit access request |
| `/courses/{slug}/units` | `CourseController` | course_units | Unit list with status badges |
| `/courses/{slug}/units/{n}` | `CourseController` | unit_detail | Unit detail, learning goals, materials |
| `/courses/{slug}/units/{n}/complete` (POST) | `CourseController` | — | Mark unit complete |
| `/courses/{slug}/units/{n}/goals/{id}/mark` (POST) | `CourseController` | — | Mark learning goal achieved |
| `/courses/{slug}/tests` | `CourseController` | course_tests | Test list with registration/progress |
| `/courses/{slug}/tests/enroll` (POST) | `CourseController` | — | Enroll in a course run |
| `/courses/{slug}/tests/unenroll/{id}` (POST) | `CourseController` | — | Unenroll from a course run |
| `/courses/{slug}/tests/register` (POST) | `CourseController` | — | Register for a test date |
| `/courses/{slug}/help` | `CourseController` | help | Course help page |
| `/legal/privacy` | `LegalController` | privacy.html | Privacy policy page |
| `/legal/impressum` | `LegalController` | impressum.html | Impressum page |
| `/courses/{slug}/instructor` | `InstructorController` | instructor_dashboard | Instructor dashboard |
| `/courses/{slug}/instructor/overview` | `InstructorController` | participant_overview | All participants, per-course |
| `/courses/{slug}/instructor/requests` | `InstructorController` | manage_access_requests | Access request management |
| `/courses/{slug}/instructor/participants` | `InstructorController` | manage_participants | Participant roster (pace/remove) |
| `/courses/{slug}/instructor/courseruns` | `InstructorController` | manage_course_runs | Run list with filters |
| `/courses/{slug}/instructor/courseruns/new` | `InstructorController` | course_run_form | Create run form |
| `/courses/{slug}/instructor/courseruns/{id}/edit` | `InstructorController` | course_run_form | Edit run form |
| `/courses/{slug}/instructor/courseruns/{id}/schedule` | `InstructorController` | course_run_schedule | Week/pace grid for a run |
| `/courses/{slug}/instructor/courseruns/{id}/testdates` | `InstructorController` | course_run_testdates | Test dates list + create form |
| `/courses/{slug}/instructor/test-dates/{id}/results` | `InstructorController` | record_test_results | Record test result form |
| `/courses/{slug}/instructor/test-dates/{id}/export` | `InstructorController` | — | Export registrations CSV |

## Domain Model (Entities)

```
Course ────< Unit ────< LearningGoal ────< LearningGoalProgress
    │            │
    │            < UnitProgress >── User
    │
    <── CourseUser (joins User + Course, pace/instructor/participant flags)
    │
    ├──< CourseRun (semester/studyProgram/courseLevel/instructor/weeks/excludedWeeks/testDateCount/enrollmentOpen)
    │      │
    │      └──< CourseRunEnrollment (user + courseRun, sequence, enrolledAt)
    │
    ├──< Test ────< TestRegistration >── TestResult
    │            <── TestDate (scheduledAt, registrationDeadline, courseRun FK)
    │
    ├──< CourseAccessRequest (user + course, requestedAt)
    │
    └──< ActivityLog (user + course, activityType, entityType, entityId, metadata)

User ──< PrivacyConsent (user, grantedAt)
```

**Key relationships:**
- `CourseUser` joins `User` → `Course` with role flags (`participant`, `instructor`) and `pace`.
- A participant can be enrolled in multiple `CourseRun`s via `CourseRunEnrollment` (by sequence order).
- `CourseRun.instructor` is a LAZY `User`; unset instructors appear as "Needs review".
- `TestDate` belongs to a `CourseRun`; `TestRegistration` links a `User` → `Test` + `TestDate`.
- `LearningGoalProgress` and `UnitProgress` both join `User` to their respective entities.

## Services

| Service | Responsibility |
|---|---|
| `ProgressService` | Schedule building (units, tests), status calculation, instructor overview rows |
| `ActivityService` | Logging activity events (unit start/finish, goal complete, material click, test register/unregister) |
| `UserDetailsServiceImpl` | Spring Security user details loader from `UserRepository` |

## Template Architecture

- `base.html` — shared layout with four named fragments: `head(title)`, `header`, `flash`, `footer`, `course-sidebar(course, ctx, activePage)`, and `sidebar-script`.
- All templates extend fragments via `th:replace="~{base :: fragmentName}"`.
- Flash message variants: `successMessage`, `errorMessage`, `infoMessage`, `warningMessage` (rendered in the `flash` fragment).
- The sidebar (`course-sidebar`) has two sections: participant navigation (Overview/Units/Tests/Help) and instructor navigation (Dashboard/Overview/Course Runs/Access Requests/Participants).
- Instructor pages use `activePage` to highlight the current nav link.

## Configuration Files

| File | Purpose |
|---|---|
| `application.properties` | DataSource (SQLite URL), JPA/Hibernate dialect, `spring.sql.init` mode |
| `data.sql` | Seed data: users, courses, units, tests, learning goals, course runs |
| `pom.xml` | Spring Boot 3.3 parent, Java 21, xerial sqlite-jdbc 3.46.0.0 |

## Key Patterns

### Controllers are thin — services hold logic
Controllers resolve the authenticated user from `principal.getName()` (email), build a `CourseContext` via `courseUserRepository.findByUserAndCourse()`, and delegate to `ProgressService` for scheduling/status computation.

### POST-Redirect-GET everywhere
All mutations use `redirect:` view names with `RedirectAttributes` for flash messages. Never return a model-driven view after a POST.

### Eager-fetch to avoid N+1
Repository queries that are used in views always use `JOIN FETCH` for relations that the template reads (e.g., `findByCourseWithInstructor`, `findWithCourseById`). This is critical because open-in-view is disabled.

### Status badges follow domain conventions
Unit status CSS classes: `status-grey`, `status-red`, `status-yellow`, `status-blue`, `status-green`. Test status: `status-grey`, `status-pending`, `status-passed`, `status-red`. Participant overview: `status-green`, `status-yellow`, `status-red` (On track / Behind / At risk).

### User resolution
`principal.getName()` returns the user's email. Use `userRepository.findByEmail(email)` to get the `User` entity. `User.getDisplayName()` is the display name; `User.getUsername()` is the username used in enrollment selects.

## Security

- Form login at `/accounts/login` with BCrypt passwords.
- All paths require authentication except `/accounts/login`, `/css/**`, `/js/**`, `/static/**`, `/legal/**`.
- Logout uses GET at `/logout` (with session invalidation).
- Instructor pages guard via `requireInstructor(ctx)` which checks `ctx.canInstruct()` (`isInstructor || isStaff`).
- Participant pages guard via `ctx.canAccess()` (`isParticipant || isInstructor || isStaff`).

## Change Guidelines

- Make minimal, focused changes. Do not refactor unless asked.
- Match the style of surrounding code (no comments in simple helpers like `trimToNull`, `orEmpty`).
- No new dependencies without asking.
- No abstractions for one-time operations.
- No error handling for scenarios that can't happen.
- Always add `@Table(name = "...")` to every new entity.
- `activity_log` table is singular (not `activity_logs`).
- CSRF is handled automatically — never disable it.
- Unset identity attributes on CourseRun (instructor, studyProgram, courseLevel) show as "Needs review" rather than blank or null.
