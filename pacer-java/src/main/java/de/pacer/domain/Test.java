package de.pacer.domain;

import jakarta.persistence.*;

@Entity
@Table(name = "tests",
       indexes = @Index(name = "ux_tests_course_running", columnList = "course_id, running_number", unique = true))
public class Test {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "course_id", nullable = false)
    private Course course;

    @Column(name = "running_number", nullable = false)
    private int runningNumber;

    @Column(nullable = false)
    private String title;

    @Column(columnDefinition = "TEXT")
    private String description;

    // PROTECT: never delete a unit if tests reference it
    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "after_unit_id")
    private Unit afterUnit;

    public Test() {}

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public Course getCourse() { return course; }
    public void setCourse(Course course) { this.course = course; }

    public int getRunningNumber() { return runningNumber; }
    public void setRunningNumber(int runningNumber) { this.runningNumber = runningNumber; }

    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }

    public String getDescription() { return description; }
    public void setDescription(String description) { this.description = description; }

    public Unit getAfterUnit() { return afterUnit; }
    public void setAfterUnit(Unit afterUnit) { this.afterUnit = afterUnit; }
}
