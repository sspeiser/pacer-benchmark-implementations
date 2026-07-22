package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDateTime;

@Entity
@Table(name = "courses")
public class Course {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false)
    private String title;

    @Column(columnDefinition = "TEXT")
    private String description;

    @Column(unique = true, nullable = false)
    private String slug;

    @Column(name = "sprint_course_runs")
    private int sprintCourseRuns = 1;

    @Column(name = "normal_course_runs")
    private int normalCourseRuns = 2;

    @Column(name = "marathon_course_runs")
    private int marathonCourseRuns = 3;

    @Column(name = "created_at")
    private LocalDateTime createdAt = LocalDateTime.now();

    @Column(name = "updated_at")
    private LocalDateTime updatedAt = LocalDateTime.now();

    public Course() {}

    @PreUpdate
    protected void onUpdate() {
        updatedAt = LocalDateTime.now();
    }

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }

    public String getDescription() { return description; }
    public void setDescription(String description) { this.description = description; }

    public String getSlug() { return slug; }
    public void setSlug(String slug) { this.slug = slug; }

    public int getSprintCourseRuns() { return sprintCourseRuns; }
    public void setSprintCourseRuns(int sprintCourseRuns) { this.sprintCourseRuns = sprintCourseRuns; }

    public int getNormalCourseRuns() { return normalCourseRuns; }
    public void setNormalCourseRuns(int normalCourseRuns) { this.normalCourseRuns = normalCourseRuns; }

    public int getMarathonCourseRuns() { return marathonCourseRuns; }
    public void setMarathonCourseRuns(int marathonCourseRuns) { this.marathonCourseRuns = marathonCourseRuns; }

    public LocalDateTime getCreatedAt() { return createdAt; }
    public void setCreatedAt(LocalDateTime createdAt) { this.createdAt = createdAt; }

    public LocalDateTime getUpdatedAt() { return updatedAt; }
    public void setUpdatedAt(LocalDateTime updatedAt) { this.updatedAt = updatedAt; }
}
