package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDateTime;

/**
 * Stores the result of a test registration. Scores are now stored as percentages (0-100),
 * replacing the previous points-based system with per-test divisors.
 */
@Entity
@Table(name = "test_results")
public class TestResult {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    /**
     * The registration for which this result is recorded (links to the specific test/test_date/user combination).
     */
    @OneToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "test_registration_id", nullable = false, unique = true)
    private TestRegistration testRegistration;

    /**
     * Whether this participant attended (or took part in) the test session. Always set when recording a result.
     */
    @Column(nullable = false)
    private boolean attended = false;

    /**
     * The score expressed as a percentage from 0 to 100, inclusive. Fractional values are supported and precise.
     * Null indicates the test has not yet been graded (no score recorded).
     */
    @Column(name = "percentage", nullable = true)
    private Double percentage;

    /**
     * Whether this test was passed according to its grading criteria:
     * - For tests 1,2,4,5 of a course: passed if >= 50% score
     * - For tests 3 and 6 of a course (which have divisor=30): need to check separately in business logic.
     */
    @Column(name = "passed", nullable = true)
    private Boolean passed;

    /**
     * Instructor notes or comments about this test result, for context that doesn't fit into structured fields.
     */
    @Column(columnDefinition = "TEXT")
    private String notes;

    /**
     * Timestamp when the score was last recorded/updated by an instructor. Always set on creation and update.
     */
    @Column(name = "recorded_at", nullable = false)
    private LocalDateTime recordedAt = null;

    /**
     * The user (instructor or TA) who entered this test result. Links to User entity for audit trail purposes.
     */
    @ManyToOne(fetch = FetchType.LAZY, optional = true)
    @JoinColumn(name = "recorded_by_id")
    private User recordedBy;

    public TestResult() {
        // Constructor - recorded_at will be set automatically when saved via JPA listeners or manually
    }

    /** Get the unique identifier for this result. */
    public Long getId() { return id; }

    /** Set the test registration that owns this result. Required relationship. */
    public void setId(Long id) { this.id = id; }

    /** Get linked TestRegistration - links to specific user's attempt of a specific test at a date/time. */
    public TestRegistration getTestRegistration() { return testRegistration; }

    /** Set the associated TestRegistration for this result (required). */
    public void setTestRegistration(TestRegistration testRegistration) { this.testRegistration = testRegistration; }

    /** Get whether student attended - always present after saving. */
    public boolean isAttended() { return attended; }

    /** Whether participant was physically present and engaged in the exam session. Always stored when result recorded.*/
    public void setAttended(boolean attended) { this.attended = attended; }

    /** Get score as percentage - null means not yet graded, otherwise 0-100 inclusive fractional value allowed. */
    public Double getPercentage() { return percentage; }

    /**
     * Legacy compatibility method for systems reading "points" field expecting Integer values in old format (scale-based).
     * Always returns null since new system stores scores directly as percentages - no transformation needed at runtime.
     * Use {@link #getPercentage()} instead of this deprecated getter which was previously used for raw integer points before the percentage migration.
     */
    @Deprecated(since = "1.0")
    public Integer getPoints() { return null; }

    /** Set the test's result expressed directly as a percentage (e.g., 87.5). Null for ungraded tests.
     * @param percentage must be in range [0, 100]. Use validation before calling to reject invalid input.
     */
    public void setPercentage(Double percentage) { this.percentage = percentage; }

    /** Get whether test was passed per course grading rules (50% threshold for standard tests).*/
    public Boolean getPassed() { return passed; }

    /** Set pass/fail status based on business logic. Null if decision not yet made or grade pending review. */
    public void setPassed(Boolean passed) { this.passed = passed; }

    /** Get instructor notes/comments for context about grading decisions, special circumstances, etc. */
    public String getNotes() { return notes; }

    /** Set additional commentary on this result by the grader (instructor/TA). Optional field.*/
    public void setNotes(String notes) { this.notes = notes; }

    /** Get timestamp when score was last updated - always present after first save or update to ensure auditability. */
    LocalDateTime getRecordedAt() { return recordedAt; }

    /** When the test result data was captured/entered into system, automatically populated on persist/update cycles unless explicitly cleared (not recommended).*/
    public void setRecordedAt(LocalDateTime recordedAt) { this.recordedAt = recordedAt; }

    /** Get instructor who graded and entered this score for accountability and traceability purposes. */
    User getRecordedBy() { return recordedBy; }

    /** Set the user/instructor responsible for recording this result - enables audit trail back to person grading it.*/
    public void setRecordedBy(User recordedBy) { this.recordedBy = recordedBy; }
}
