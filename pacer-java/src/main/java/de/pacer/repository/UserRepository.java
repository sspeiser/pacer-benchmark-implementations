package de.pacer.repository;

import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface UserRepository extends JpaRepository<User, Long> {
    Optional<User> findByEmail(String email);
    boolean existsByEmail(String email);

    /** Find all users with staff role */
    List<User> findByIsStaffTrue();

    /** Find staff user IDs and course instructor user IDs merged (union) for a given course. */
    @Query("""
            SELECT u FROM User u
            WHERE u.isStaff = true
               OR EXISTS (
                   SELECT cu FROM CourseUser cu
                   WHERE cu.user = u AND cu.course.id = :courseId AND cu.isInstructor = true
               )
            ORDER BY u.username
            """)
    List<User> findAssignableUsersForCourse(@Param("courseId") Long courseId);
}
