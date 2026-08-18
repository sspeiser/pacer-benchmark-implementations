package de.pacer.web.dto;

import java.time.LocalDate;

/**
 * Submitted values of the course-run create/edit form. Field names mirror
 * the form's HTML control names; semester and identity attributes may be
 * blank (a run may be missing identity attributes — "Needs review").
 */
public class RunForm {

    private String title;
    private String semester;
    private String studyProgram;
    private String courseLevel;
    private Long instructorId;
    private String status = "active";
    private LocalDate startDate;
    private LocalDate endDate;
    private Integer weeks = 12;
    private String excludedWeeks = "";
    private Integer testDateCount = 6;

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

    public Integer getWeeks() { return weeks; }
    public void setWeeks(Integer weeks) { this.weeks = weeks; }

    public String getExcludedWeeks() { return excludedWeeks; }
    public void setExcludedWeeks(String excludedWeeks) { this.excludedWeeks = excludedWeeks; }

    public Integer getTestDateCount() { return testDateCount; }
    public void setTestDateCount(Integer testDateCount) { this.testDateCount = testDateCount; }
}
