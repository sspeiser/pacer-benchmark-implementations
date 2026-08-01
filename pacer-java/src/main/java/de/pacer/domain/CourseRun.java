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

    @Column
    private String semester;

    @Column(name = "study_program")
    private String studyProgram;

    @Column(name = "course_level")
    private String courseLevel;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "instructor_id")
    private User assignedInstructor;

    @Column(nullable = false, length = 20)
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

    public User getAssignedInstructor() { return assignedInstructor; }
    public void setAssignedInstructor(User assignedInstructor) { this.assignedInstructor = assignedInstructor; }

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

    /**
     * Human-readable status label (capitalized first letter).
     */
    public String getStatusDisplayName() {
        if (status == null || status.isEmpty()) return "Active";
        return status.substring(0, 1).toUpperCase() + status.substring(1);
    }

    /**
     * Returns true if any identity attribute is unset.
     */
    public boolean needsReview() {
        return semester == null || semester.isBlank()
                || studyProgram == null || studyProgram.isBlank()
                || courseLevel == null || courseLevel.isBlank()
                || assignedInstructor == null;
    }

    /**
     * Returns true if the run is in "demo" status.
     */
    public boolean isDemo() {
        return "demo".equalsIgnoreCase(status);
    }
}
