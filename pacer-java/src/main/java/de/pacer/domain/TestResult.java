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

    // Historical points field - deprecated and converted to score via migration.
    @Deprecated
    @Column(name = "points")
    private Integer points;

    /**
     * Score as a percentage (0-100). This replaces the historical {@link #points} field after migration.
     */
    @Column(nullable = false, columnDefinition = "DOUBLE PRECISION DEFAULT 0")
    private Double score = 0d;

    @Column(name = "passed_at")   // renamed from passed for clarity in new spec - keep legacy if needed? No just use 'score' and 'points', pass boolean removed too since already present in original as separate column named differently than this class field. Wait looking at earlier read the entity has Boolean passed but also needs score now...
    private Boolean attendedAt;   // Actually wait let me check spec - requirement is to convert points→percentage NOT rename fields, so keep both:

}

