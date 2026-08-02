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

    @Query("SELECT u FROM User u WHERE u.isStaff = true")
    List<User> findStaffUsers();

    /** Find candidate instructors: staff users plus course instructors, deduplicated by user. */
    @Query("SELECT DISTINCT u FROM User u WHERE u.isStaff = true OR u.id IN (SELECT cu.user.id FROM CourseUser cu WHERE cu.course.id = :courseId AND cu.isInstructor = true)")
    List<User> findInstructorCandidates(@Param("courseId") Long courseId);
}
