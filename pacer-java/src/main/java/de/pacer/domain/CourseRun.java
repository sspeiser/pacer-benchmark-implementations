package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDate;

@Entity
@Table(name = "course_runs")
public class CourseRun {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "course_id", nullable = false)
    private Course course;

    @Column(nullable = false)
    private String title;

    @Column(name = "start_date", nullable = false)
    private LocalDate startDate;

    @Column(name = "end_date", nullable = false)
    private LocalDate endDate;

    @Column(nullable = false)
    private int weeks = 12;

    // JSON string, e.g. "[]" or "[2, 5]"
    @Column(name = "excluded_weeks", columnDefinition = "TEXT")
    private String excludedWeeks = "[]";

    @Column(name = "test_date_count")
    private int testDateCount = 6;

    @Column(name = "enrollment_open")
    private boolean enrollmentOpen = true;

    // Identity attributes. Nullable: a pre-existing run (or a deliberately
    // incomplete new run) may lack them, surfaced as "Needs review".
    @Column(name = "semester")
    private String semester;

    @Column(name = "study_program")
    private String studyProgram;

    @Column(name = "course_level")
    private String courseLevel;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "instructor_id")
    private User instructor;

    // One of "active", "completed", "demo" (lowercase; badge renders capitalised).
    // The column is nullable in the DB so that Hibernate's schema migration can
    // ADD COLUMN on a non-empty table (a NOT NULL column without a default would
    // be rejected by SQLite), leaving pre-existing rows NULL for
    // CourseRunStatusMigration to backfill. New runs are always given a status
    // by the create/edit forms.
    @Column(name = "status")
    private String status = "active";

    public CourseRun() {}

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public Course getCourse() { return course; }
    public void setCourse(Course course) { this.course = course; }

    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }

    public LocalDate getStartDate() { return startDate; }
    public void setStartDate(LocalDate startDate) { this.startDate = startDate; }

    public LocalDate getEndDate() { return endDate; }
    public void setEndDate(LocalDate endDate) { this.endDate = endDate; }

    public int getWeeks() { return weeks; }
    public void setWeeks(int weeks) { this.weeks = weeks; }

    public String getExcludedWeeks() { return excludedWeeks; }
    public void setExcludedWeeks(String excludedWeeks) { this.excludedWeeks = excludedWeeks; }

    public int getTestDateCount() { return testDateCount; }
    public void setTestDateCount(int testDateCount) { this.testDateCount = testDateCount; }

    public boolean isEnrollmentOpen() { return enrollmentOpen; }
    public void setEnrollmentOpen(boolean enrollmentOpen) { this.enrollmentOpen = enrollmentOpen; }

    public String getSemester() { return semester; }
    public void setSemester(String semester) { this.semester = semester; }

    public String getStudyProgram() { return studyProgram; }
    public void setStudyProgram(String studyProgram) { this.studyProgram = studyProgram; }

    public String getCourseLevel() { return courseLevel; }
    public void setCourseLevel(String courseLevel) { this.courseLevel = courseLevel; }

    public User getInstructor() { return instructor; }
    public void setInstructor(User instructor) { this.instructor = instructor; }

    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }

    /** Capitalised badge label: "active" -> "Active". */
    public String getStatusLabel() {
        if (status == null || status.isBlank()) {
            return "";
        }
        return Character.toUpperCase(status.charAt(0)) + status.substring(1);
    }

    /** CSS modifier class for the status badge. */
    public String getStatusCss() {
        if (status == null) {
            return "status-grey";
        }
        return switch (status) {
            case "active" -> "status-green";
            case "completed" -> "status-completed";
            case "demo" -> "status-pending";
            default -> "status-grey";
        };
    }
}
