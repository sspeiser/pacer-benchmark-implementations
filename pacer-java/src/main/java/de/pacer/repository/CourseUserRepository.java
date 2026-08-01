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

    // Find course users by IDs with user eagerly loaded (for run enrollment pages).
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.id IN :ids")
    List<CourseUser> findByIdsIn(@Param("ids") List<Long> ids);

    // Find course users by userIds with user eagerly loaded.
    @Query("SELECT cu FROM CourseUser cu JOIN FETCH cu.user WHERE cu.user.id IN :userIds AND cu.course = :course AND cu.isParticipant = true")
    List<CourseUser> findByUserIdsAndCourse(@Param("userIds") List<Long> userIds, @Param("course") Course course);
}
