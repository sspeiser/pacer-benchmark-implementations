package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDateTime;

@Entity
@Table(name = "test_results")
public class TestResult {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @OneToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "test_registration_id", nullable = false, unique = true)
    private TestRegistration testRegistration;

    @Column(nullable = false)
    private boolean attended = false;

    /** Score as a percentage (0-100). */
    @Column(name = "percentage")
    private Double percentage;

    /** Kept temporarily so Hibernate does not drop the `points` column at startup.
     *  Data is migrated to {@link #percentage} by {@code TestResultMigration}. */
    @Column(name = "points")
    private Integer points;

    @Column
    private Boolean passed;

    @Column(columnDefinition = "TEXT")
    private String notes;

    @Column(name = "recorded_at")
    private LocalDateTime recordedAt = LocalDateTime.now();

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "recorded_by_id")
    private User recordedBy;

    public TestResult() {}

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public TestRegistration getTestRegistration() { return testRegistration; }
    public void setTestRegistration(TestRegistration testRegistration) { this.testRegistration = testRegistration; }

    public boolean isAttended() { return attended; }
    public void setAttended(boolean attended) { this.attended = attended; }

    /** @return the score as a percentage (0-100), or null if not yet graded. */
    public Double getPercentage() { return percentage; }
    public void setPercentage(Double percentage) { this.percentage = percentage; }

    /** @deprecated Use {@link #getPercentage()} instead. */
    @Deprecated(since = "migration to percentage", forRemoval = true)
    public Integer getPoints() { return points; }
    @Deprecated(since = "migration to percentage", forRemoval = true)
    public void setPoints(Integer points) { this.points = points; }

    public Boolean getPassed() { return passed; }
    public void setPassed(Boolean passed) { this.passed = passed; }

    public String getNotes() { return notes; }
    public void setNotes(String notes) { this.notes = notes; }

    public LocalDateTime getRecordedAt() { return recordedAt; }
    public void setRecordedAt(LocalDateTime recordedAt) { this.recordedAt = recordedAt; }

    public User getRecordedBy() { return recordedBy; }
    public void setRecordedBy(User recordedBy) { this.recordedBy = recordedBy; }
}
