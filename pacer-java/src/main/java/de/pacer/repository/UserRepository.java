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

    /** Find all staff users, ordered by username. */
    List<User> findByIsStaffTrueOrderByUsername();

    /** Find instructors for a course (who may not have staff role). */
    @Query("SELECT DISTINCT u FROM CourseUser cu JOIN cu.user u " +
           "WHERE cu.course.id = :courseId AND cu.isInstructor = true ORDER BY u.username")
    List<User> findInstructorsByCourseId(@Param("courseId") Long courseId);
}
