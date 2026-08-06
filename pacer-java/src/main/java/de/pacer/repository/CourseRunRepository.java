package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {
    List<CourseRun> findByCourseOrderByStartDate(Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    // Eagerly loads the (nullable) instructor so the list can render its username
    // without open-in-view; instructor is otherwise LAZY.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    // Eagerly loads course (and the nullable instructor) so callers can read them
    // without open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find active runs where this user is the assigned instructor, for a given course.
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status = 'active' AND r.instructor = :user ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseAndInstructor(@Param("course") Course course, @Param("user") User user);

    // Find active runs for a given course (without instructor join; returns detached entities).
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status = 'active' ORDER BY r.startDate DESC")
    List<CourseRun> findActiveByCourse(@Param("course") Course course);
}
