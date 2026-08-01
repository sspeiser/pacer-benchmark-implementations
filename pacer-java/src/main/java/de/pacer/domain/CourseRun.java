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

    // Identity attributes (new)
    @Column(columnDefinition = "TEXT")
    private String semester;

    @Enumerated(EnumType.STRING)
    @Column(name = "study_program", columnDefinition = "TEXT")
    private StudyProgram studyProgram;

    @Enumerated(EnumType.STRING)
    @Column(name = "course_level", columnDefinition = "TEXT")
    private CourseLevel courseLevel;

    // Instructor who is assigned to this run (new)
    @ManyToOne(fetch = FetchType.LAZY, optional = true)
    @JoinColumn(name = "instructor_id")
    private User instructor;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, columnDefinition = "TEXT default 'ACTIVE'")
    private RunStatus status = RunStatus.ACTIVE;

    public enum StudyProgram {
        BIF, BWI
    }

    public enum CourseLevel {
        PRO_1, PRO_2
    }

    // For legacy compatibility with existing data - will be added via migration or manually entered later
    @Transient
    private static final String DEFAULT_STATUS = "ACTIVE";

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

    // Identity attributes getters/setters (new)
    public String getSemester() { return semester; }
    public void setSemester(String semester) { this.semester = semester; }

    public StudyProgram getStudyProgram() { return studyProgram; }
    public void setStudyProgram(StudyProgram studyProgram) { this.studyProgram = studyProgram; }

    public CourseLevel getCourseLevel() { return courseLevel; }
    public void setCourseLevel(CourseLevel courseLevel) { this.courseLevel = courseLevel; }

    // Instructor is optional - can be null initially until assignment happens
    public User.getInstructor() { return instructor; }
    public void setInstructor(User instructor) { this.instructor = instructor; }

    public RunStatus getStatus() { return status; }
    public void setStatus(RunStatus status) { this.status = status; }

    // For backward compatibility - keep default in constructor for old code paths
}


