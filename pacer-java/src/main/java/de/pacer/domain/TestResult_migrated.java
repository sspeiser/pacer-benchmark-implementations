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
     * Stores the score as a percentage (0-100). Null means not yet graded.
     */
    @Transient  // Use only for migration calculations internally via service layer
    
    public TestResult() {}

    // ... getters/setters would be here but simplified - see full file below 
}
