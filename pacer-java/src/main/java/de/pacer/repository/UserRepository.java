package de.pacer.repository;

import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import java.util.List;
import java.util.Optional;

public interface UserRepository extends JpaRepository<User, Long> {
    Optional<User> findByEmail(String email);
    boolean existsByEmail(String email);
    Optional<User> findByUsername(String username);

    // The entity field is isStaff (field-based access), so a derived query name
    // would be ambiguous; use an explicit JPQL query instead.
    @Query("SELECT u FROM User u WHERE u.isStaff = true")
    List<User> findAllStaff();
}
