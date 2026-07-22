# Pacer – Java / Spring Boot

Course management system implemented in Java 21 + Spring Boot 3.3.

## Quick Start

```bash
./mvnw spring-boot:run
```

Open http://localhost:8080

## Tech Stack

| Layer      | Technology                          |
|------------|-------------------------------------|
| Framework  | Spring Boot 3.3                     |
| Web        | Spring MVC + Thymeleaf 3            |
| Database   | SQLite via Hibernate + JPA          |
| Security   | Spring Security 6 (BCrypt, sessions)|
| Build      | Maven                               |
| Java       | 21 (records, sealed classes)        |

## Features

- Email-based login with BCrypt passwords
- Privacy consent gate (GDPR-style)
- Course access request workflow
- Unit progress tracking (auto-start on view)
- Learning goal tracking (one-way mark)
- Material click logging
- Test registration & scheduling
- Pace-based unit/test schedule calculation (sprint/normal/marathon)
- Instructor dashboard: access requests, participants, course runs, test results
- CSV export (participant overview, test date registrations)

## Development

```bash
./mvnw compile           # Compile check
./mvnw spring-boot:run   # Run development server
./mvnw test              # Run tests
./mvnw package           # Build JAR → target/pacer-0.1.0.jar
java -jar target/pacer-0.1.0.jar   # Run production JAR
```

The SQLite database is created as `pacer.db` in the working directory.
