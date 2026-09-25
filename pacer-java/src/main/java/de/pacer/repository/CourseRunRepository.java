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

    // Active runs where a given user is the assigned instructor, with course eagerly loaded.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor " +
           "WHERE r.instructor = :instructor AND r.status = 'active' ORDER BY r.startDate")
    List<CourseRun> findByInstructorAndStatusActive(@Param("instructor") User instructor);

    // Find non-demo runs of a course that are not in the excluded IDs — used for move target selection.
    @Query("SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.status != 'demo' AND r.id NOT IN :excludedIds ORDER BY r.startDate")
    List<CourseRun> findNonDemoRunsNotIn(@Param("courseId") Long courseId, @Param("excludedIds") List<Long> excludedIds);
}
