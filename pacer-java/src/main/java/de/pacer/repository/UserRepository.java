package de.pacer.repository;

import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;
import java.util.Optional;

public interface UserRepository extends JpaRepository<User, Long> {
    Optional<User> findByEmail(String email);
    boolean existsByEmail(String email);

    /**
     * Find all users with staff role (instructors and admins).
     */
    List<User> findByIsStaffTrue();
}
