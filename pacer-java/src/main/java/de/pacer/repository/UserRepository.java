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

    // Find all staff users
    List<User> findByIsStaffTrue();

    // Find all instructors of a course (staff users + course instructors)
    @Query("SELECT DISTINCT u FROM User u WHERE u.isStaff = true OR " +
           "(SELECT COUNT(cu) FROM CourseUser cu WHERE cu.user = u AND cu.course.id = :courseId AND cu.isInstructor = true) > 0 " +
           "ORDER BY u.username")
    List<User> findInstructorCandidatesForCourse(@Param("courseId") Long courseId);
}
