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

    // Identity attributes (added per spec)
    @Column(name = "semester", nullable = false, columnDefinition = "TEXT DEFAULT ''")
    private String semester = "";  // "" means unset/needs review

    @Column(name = "study_program", nullable = false, length = 10, columnDefinition = "TEXT NOT NULL DEFAULT 'unknown'")
    private String studyProgram = "unknown";  // "", null treated as unknown; default for migration

    @Column(name = "course_level", nullable = false, length = 20, columnDefinition = "TEXT NOT NULL DEFAULT 'unknown'")
    private String courseLevel = "unknown";   // "", null treated as unknown; default for migration

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "instructor_id")
    private User instructor;

    @Column(nullable = false, length = 20, columnDefinition = "TEXT NOT NULL DEFAULT 'active'")
    private String status = "active";  // lowercase: active, completed, demo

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

    // Identity attribute getters/setters
    public String getSemester() { return semester; }
    public void setSemester(String semester) { this.semester = semester != null ? semester : ""; }

    public String getStudyProgram() { return studyProgram == null || "".equals(studyProgram.trim()) ? "unknown" : studyProgram; }
    public void setStudyProgram(String program) { if (program != null && !"".equals(program)) this.studyProgram = program; else this.studyProgram = ""; }

    public String getCourseLevel() { return courseLevel == null || "".equals(courseLevel.trim()) ? "unknown" : courseLevel; }
    public void setCourseLevel(String level) { if (level != null && !"".equals(level)) this.courseLevel = level; else this.courseLevel = ""; }

    public User getInstructor() { return instructor; }
    public void setInstructor(User instructor) { this.instructor = instructor; }

    public String getStatus() { return status == null || "".equals(status.trim()) ? "active" : status.toLowerCase().trim(); }
    public void setStatus(String s) { if (s != null && !"".equals(s)) this.status = s.toLowerCase().replace(" ", "_").trim(); else this.status = ""; }

    /** Returns true if any identity attribute is unset/needs review */
    boolean needsReview() {
        return "".equals(semester.trim()) || "unknown".equals(studyProgram) || "unknown".equals(courseLevel);
    }
}
