package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseUser;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseUserRepository extends JpaRepository<CourseUser, Long> {
    Optional<CourseUser> findByUserAndCourse(User user, Course course);

    List<CourseUser> findByCourse(Course course);

    List<CourseUser> findByCourseAndIsParticipantTrue(Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isParticipant = true ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findParticipantsByCourse(@Param("course") Course course);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.course = :course AND cu.isInstructor = true")
    List<CourseUser> findInstructorsByCourse(@Param("course") Course course);

    // Eagerly loads user and course so the enrollments page can render the select
    // and the run-overview can read paces without open-in-view.
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user JOIN FETCH cu.course WHERE cu.id = :id")
    Optional<CourseUser> findByIdWithUserAndCourse(@Param("id") Long id);

    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.user = :user AND cu.course = :course")
    Optional<CourseUser> findByUserAndCourseWithUser(@Param("user") User user, @Param("course") Course course);
}
