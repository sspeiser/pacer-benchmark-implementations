package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import java.util.List;
import java.util.Optional;

public interface UserRepository extends JpaRepository<User, Long> {
    Optional<User> findByEmail(String email);
    boolean existsByEmail(String email);

    // Every staff user, together with every instructor of the given course —
    // the candidate pool for a course run's assigned instructor (FR6).
    @Query("SELECT DISTINCT u FROM User u WHERE u.isStaff = true OR u.id IN " +
           "(SELECT cu.user.id FROM CourseUser cu WHERE cu.course = :course AND cu.isInstructor = true) " +
           "ORDER BY u.username")
    List<User> findInstructorCandidates(@Param("course") Course course);
}
