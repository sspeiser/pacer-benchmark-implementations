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

    // Identity attributes — nullable until a person completes them via the edit form.
    @Column(name = "semester")
    private String semester;

    @Column(name = "study_program")
    private String studyProgram;

    @Column(name = "course_level")
    private String courseLevel;

    // User id of the assigned instructor; null when unassigned.
    @Column(name = "instructor_id")
    private Long instructorId;

    // "active" / "completed" / "demo"; display labels are Active / Completed / Demo.
    // Nullable so Hibernate can add the column to a pre-existing database; the
    // Java default and the identity migration guarantee a value for every run.
    @Column(name = "status")
    private String status = "active";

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

    public CourseRun() {}

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public Course getCourse() { return course; }
    public void setCourse(Course course) { this.course = course; }

    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }

    public String getSemester() { return semester; }
    public void setSemester(String semester) { this.semester = semester; }

    public String getStudyProgram() { return studyProgram; }
    public void setStudyProgram(String studyProgram) { this.studyProgram = studyProgram; }

    public String getCourseLevel() { return courseLevel; }
    public void setCourseLevel(String courseLevel) { this.courseLevel = courseLevel; }

    public Long getInstructorId() { return instructorId; }
    public void setInstructorId(Long instructorId) { this.instructorId = instructorId; }

    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }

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

    private String normalizedStatus() {
        if (status == null) {
            return "";
        }
        return status.trim().toLowerCase(java.util.Locale.ROOT);
    }

    // Display label for the status badge: "Active" / "Completed" / "Demo".
    public String statusLabel() {
        return switch (normalizedStatus()) {
            case "active" -> "Active";
            case "completed" -> "Completed";
            case "demo" -> "Demo";
            default -> status == null ? "" : status;
        };
    }

    // CSS classes for the status badge.
    public String statusBadgeClass() {
        return switch (normalizedStatus()) {
            case "active" -> "status status-green";
            case "completed" -> "status status-completed";
            case "demo" -> "status status-demo";
            default -> "status status-grey";
        };
    }
}
