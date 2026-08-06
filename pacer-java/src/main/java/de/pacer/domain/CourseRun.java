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

    // Assigned instructor (may be a staff user or a course instructor)
    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "assigned_instructor_id")
    private User assignedInstructor;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private CourseRunStatus status = CourseRunStatus.ACTIVE;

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

    public CourseRunStatus getStatus() { return status; }
    public void setStatus(CourseRunStatus status) { this.status = status; }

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

    /** Check if any identity attribute (semester, study_program, course_level, instructor) is missing. */
    public boolean needsReview() {
        return semester == null || semester.isBlank()
                || studyProgram == null || studyProgram.isBlank()
                || courseLevel == null || courseLevel.isBlank()
                || assignedInstructor == null;
    }

    /** Check if a specific identity attribute is missing. */
    public boolean semesterNeedsReview() {
        return semester == null || semester.isBlank();
    }

    public boolean studyProgramNeedsReview() {
        return studyProgram == null || studyProgram.isBlank();
    }

    public boolean courseLevelNeedsReview() {
        return courseLevel == null || courseLevel.isBlank();
    }

    public boolean instructorNeedsReview() {
        return assignedInstructor == null;
    }
}
