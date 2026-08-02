package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {
    List<CourseRun> findByCourseOrderByStartDate(Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    /** Runs for a course with given status, ordered by start date desc (newest first). */
    List<CourseRun> findByCourseAndStatusOrderByStartDateDesc(Course course, String status);

    /** Runs assigned to instructor with given status. */
    @Query("SELECT r FROM CourseRun r WHERE r.course.id = :courseId AND r.status = :status AND r.instructor.id = :instructorId ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseAndStatusAndInstructor(@Param("courseId") Long courseId,
                                                       @Param("status") String status,
                                                       @Param("instructorId") Long instructorId);

    /** All runs for a course ordered by start date desc. */
    List<CourseRun> findByCourseOrderByStartDateDesc(Course course);

    /** Eagerly loads course AND instructor so both lazy associations are safe. */
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);
}
