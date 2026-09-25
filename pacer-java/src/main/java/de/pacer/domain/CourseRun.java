package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDate;

@Entity
@Table(name = "course_runs")
public class CourseRun {

    public enum Status {
        ACTIVE, COMPLETED, DEMO;

        // CSS class for badge rendering
        public String cssClass() {
            return switch (this) {
                case ACTIVE -> "blue";
                case COMPLETED -> "green";
                case DEMO -> "yellow";
            };
        }
    }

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

    // Identity attributes (new in this spec)
    @Column(name = "semester")
    private String semester;

    @Column(name = "study_program")
    private String studyProgram;

    @Column(name = "course_level")
    private String courseLevel;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "instructor_id")
    private User instructor;

    // Status stored as string to match UI option values (active, completed, demo)
    // nullable=true because SQLite can't add NOT NULL columns with default to existing tables;
    // the migration sets proper values and application logic never creates null status.
    @Column(nullable = true)
    @Enumerated(EnumType.STRING)
    private Status status = Status.ACTIVE;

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

    // Identity attribute accessors
    public String getSemester() { return semester; }
    public void setSemester(String semester) { this.semester = semester; }

    public String getStudyProgram() { return studyProgram; }
    public void setStudyProgram(String studyProgram) { this.studyProgram = studyProgram; }

    public String getCourseLevel() { return courseLevel; }
    public void setCourseLevel(String courseLevel) { this.courseLevel = courseLevel; }

    public User getInstructor() { return instructor; }
    public void setInstructor(User instructor) { this.instructor = instructor; }

    public Status getStatus() { return status; }
    public void setStatus(Status status) { this.status = status; }

    // Convenience methods
    public boolean needsReview() {
        return instructor == null || studyProgram == null || courseLevel == null;
    }

    /**
     * Format for display in badges: Active, Completed, Demo
     */
    public String getStatusLabel() {
        return switch (status) {
            case ACTIVE -> "Active";
            case COMPLETED -> "Completed";
            case DEMO -> "Demo";
        };
    }
}
