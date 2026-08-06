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

    /**
     * Score as a percentage in the range 0–100. Stored as Double to support
     * fractional values (e.g. 71.67). Null means "not yet graded".
     */
    @Column(name = "percentage_score")
    private Double percentageScore;

    /**
     * @deprecated Legacy field kept for the one-time migration only. Will be removed after migration completes.
     */
    @Deprecated(since = "use percentageScore instead")
    @Column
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

    /**
     * @deprecated Use {@link #getPercentageScore()} instead.
     */
    @Deprecated(since = "use getPercentageScore()")
    public Integer getPoints() { return points; }

    /**
     * @deprecated Use {@link #setPercentageScore(Double)} instead.
     */
    @Deprecated(since = "use setPercentageScore(Double)")
    public void setPoints(Integer points) { this.points = points; }

    public Double getPercentageScore() { return percentageScore; }
    public void setPercentageScore(Double percentageScore) { this.percentageScore = percentageScore; }

    public Boolean getPassed() { return passed; }
    public void setPassed(Boolean passed) { this.passed = passed; }

    public String getNotes() { return notes; }
    public void setNotes(String notes) { this.notes = notes; }

    public LocalDateTime getRecordedAt() { return recordedAt; }
    public void setRecordedAt(LocalDateTime recordedAt) { this.recordedAt = recordedAt; }

    public User getRecordedBy() { return recordedBy; }
    public void setRecordedBy(User recordedBy) { this.recordedBy = recordedBy; }
}
