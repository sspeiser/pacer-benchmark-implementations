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
     * Score as a percentage (0-100), may be fractional.
     * May also hold legacy integer points values during migration transition, stored in Double for precision.
     */
    @Column(columnDefinition = "DOUBLE")
    private Double score;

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
     * Get the score as a percentage (0-100), may be fractional. Returns null if not yet graded.
     */
    public Double getScore() {
        return attended ? score : null;
    }

    /** Set the score directly as a percentage value in range [0, 100]. Null means not yet graded. */ 
    public void setScore(Double score) { this.score = score; }

    public Boolean getPassed() { return passed; }
    public void setPassed(Boolean passed) { this.passed = passed; }

    public String getNotes() { return notes; }
    public void setNotes(String notes) { this.notes = notes; }

    public LocalDateTime getRecordedAt() { return recordedAt; }
    public void setRecordedAt(LocalDateTime recordedAt) { this.recordedAt = recordedAt; }

    public User getRecordedBy() { return recordedBy; }
    public void setRecordedBy(User recordedBy) { this.recordedBy = recordedBy; }
}
