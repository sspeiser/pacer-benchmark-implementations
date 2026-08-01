# AGENTS.md — pacer-java

Pacer (Java) is a Spring Boot 3.3 application using Spring MVC, Thymeleaf templates, Spring Data JPA, Spring Security, and SQLite.

## Technology Stack

- **Framework**: Spring Boot 3.3 with Java 21
- **Web**: Spring MVC + Thymeleaf 3
- **Database**: Spring Data JPA + Hibernate + SQLite
- **Security**: Spring Security 6 (BCrypt, form login)
- **Build**: Maven

## Essential Commands

```bash
./mvnw spring-boot:run          # Dev server (port 8080)
./mvnw package                  # Build JAR
./mvnw test                     # Run tests
```

## Validation Checklist

Before committing, both must pass:

```bash
./mvnw compile          # No compilation errors
./mvnw test             # All tests pass
```

## Project Structure

```
src/main/java/de/pacer/
├── PacerApplication.java
├── config/          # SecurityConfig, MVC config, consent interceptor
├── domain/          # JPA entities (@Entity classes)
├── repository/      # Spring Data JPA repositories
├── service/         # Business logic (ProgressService, ActivityService)
├── controller/      # @Controller classes (thin — call service, populate Model)
└── web/             # DTOs, view helpers
src/main/resources/
├── templates/       # Thymeleaf templates
└── static/css/      # Shared stylesheet
```

## Key Patterns

### Thin Controllers

Data loading and business logic live in Services. Controllers call the service, add results to `Model`, and return a view name.

```java
@GetMapping("/{slug}/")
public String detail(@PathVariable String slug, Model model, Principal principal) {
    var ctx = courseService.getContext(slug, principal.getName());
    model.addAttribute("ctx", ctx);
    return "courses/detail";
}
```

### POST-Redirect-GET

All mutations redirect after success. Use `RedirectAttributes` for flash messages.

```java
@PostMapping("/{slug}/enroll")
public String enroll(@PathVariable String slug, Principal principal,
                     RedirectAttributes ra) {
    courseService.enroll(slug, principal.getName());
    ra.addFlashAttribute("success", "Enrolled successfully.");
    return "redirect:/courses/" + slug + "/";
}
```

### JPA Entities

Always use `@Table(name = "...")` to map to canonical table names. Material/category values are UPPERCASE strings; pace values are lowercase.

```java
@Entity
@Table(name = "course_users")
public class CourseUser {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "course_id")
    private Course course;

    @Column(name = "pace")
    private String pace;  // "sprint" / "normal" / "marathon"
}
```

### N+1 Prevention

Use `JOIN FETCH` in JPQL or `@EntityGraph` for relations needed in a view.

```java
@Query("SELECT u FROM Unit u JOIN FETCH u.learningGoals WHERE u.course = :course ORDER BY u.unitNumber")
List<Unit> findByCourseWithGoals(@Param("course") Course course);
```

### Thymeleaf Templates

```html
<!-- CSRF token injected automatically via th:action -->
<form th:action="@{/courses/{slug}/enroll(slug=${ctx.course.slug})}" method="post">
    <button type="submit">Enroll</button>
</form>

<!-- Flash messages (set via RedirectAttributes) -->
<div th:if="${success}" class="flash-success" th:text="${success}"></div>
<div th:if="${error}" class="flash-error" th:text="${error}"></div>

<!-- Conditional rendering -->
<div th:if="${ctx.isInstructor}">instructor controls here</div>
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

Attendance, grading and outcome are separate facts. A test is only ever **Failed**
when the student attended *and* a failing result was recorded — never merely
because it is ungraded or because the student was absent.

| Status          | CSS Class          | Condition                                                  |
|-----------------|--------------------|-------------------------------------------------------------|
| Not yet due     | `status-grey`      | Due date in future, and either never registered or recorded absent |
| Overdue         | `status-red`       | Due date passed, and either never registered or recorded absent |
| Registered      | `status-registered`| Registered or attended, no pass/fail recorded yet (never Failed/Overdue, regardless of due date) |
| Passed          | `status-passed`    | Attended, passing result recorded                          |
| Failed          | `status-red`       | Attended, and a failing result recorded — never for an absence |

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

Effective weeks = total calendar weeks across enrolled course runs, minus excluded weeks. Due date = Sunday of that week in the relevant course run. Week anchor: first Sunday ≥ `run.startDate`, Europe/Berlin timezone.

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
- Login uses email address — `principal.getName()` returns the email.
- Always add `@Table(name = "...")` to every new entity to match canonical table names.
- `activity_log` table is singular (not `activity_logs`).
- CSRF is handled automatically by Spring Security + Thymeleaf — never disable it.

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
