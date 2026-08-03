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

    /**
     * Find all user ids who are instructors of a course.
     */
    @Query("SELECT cu.user.id FROM CourseUser cu WHERE cu.course = :course AND cu.isInstructor = true")
    List<Long> findInstructorUserIdsByCourse(@Param("course") Course course);

    /**
     * Find participants by their IDs, eagerly loading the user.
     */
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.id IN :ids ORDER BY cu.user.lastName, cu.user.firstName")
    List<CourseUser> findByIdsWithUser(@Param("ids") List<Long> ids);
}
