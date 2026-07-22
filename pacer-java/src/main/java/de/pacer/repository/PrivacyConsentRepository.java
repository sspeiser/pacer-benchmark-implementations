package de.pacer.repository;

import de.pacer.domain.PrivacyConsent;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;

public interface PrivacyConsentRepository extends JpaRepository<PrivacyConsent, Long> {
    Optional<PrivacyConsent> findByUser(User user);
    boolean existsByUser(User user);
}
