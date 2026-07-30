package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDate;
import java.util.List;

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

    private String semester;

    private String studyProgram;

    private String courseLevel;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "instructor_id")
    private User instructor;

    private String status; // "active", "completed", "demo"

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

    public User getInstructor() { return instructor; }
    public void setInstructor(User instructor) { this.instructor = instructor; }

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

    /** Whether the run needs review (any of instructor/studyProgram/courseLevel is null). */
    public boolean needsReview() {
        return instructor == null || studyProgram == null || courseLevel == null;
    }

    /** Parse excluded weeks JSON array into a list of integers. */
    public List<Integer> getExcludedWeeksAsList() {
        if (excludedWeeks == null || excludedWeeks.isBlank()) {
            return List.of();
        }
        try {
            com.fasterxml.jackson.databind.ObjectMapper mapper = new com.fasterxml.jackson.databind.ObjectMapper();
            return mapper.readValue(excludedWeeks,
                    new com.fasterxml.jackson.core.type.TypeReference<List<Integer>>() {});
        } catch (Exception e) {
            return List.of();
        }
    }

    /** Convert excluded weeks list back to JSON string. */
    public void setExcludedWeeksFromList(List<Integer> weeks) {
        if (weeks == null || weeks.isEmpty()) {
            this.excludedWeeks = "[]";
        } else {
            try {
                com.fasterxml.jackson.databind.ObjectMapper mapper = new com.fasterxml.jackson.databind.ObjectMapper();
                this.excludedWeeks = mapper.writeValueAsString(weeks);
            } catch (Exception e) {
                this.excludedWeeks = "[]";
            }
        }
    }

    /** Return excluded weeks as a comma-separated string for form display. */
    public String getExcludedWeeksAsString() {
        List<Integer> list = getExcludedWeeksAsList();
        return list.isEmpty() ? "" : list.stream().map(String::valueOf).collect(java.util.stream.Collectors.joining(","));
    }
}
