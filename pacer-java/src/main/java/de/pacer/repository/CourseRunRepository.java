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

    /**
     * Find all runs for a course, optionally filtered by status (case-insensitive).
     */
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course" +
            " AND (:status IS NULL OR r.status = :status)")
    List<CourseRun> findByCourseAndOptionalStatus(@Param("course") Course course,
                                                  @Param("status") String status);

    /**
     * Find all runs for a course with instructor eagerly loaded, optionally filtered by status.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r " +
            "LEFT JOIN FETCH r.instructor " +
            "WHERE r.course = :course" +
            " AND (:status IS NULL OR r.status = :status)")
    List<CourseRun> findByCourseWithInstructorAndOptionalStatus(@Param("course") Course course,
                        @Param("status") String status);

    /**
     * Find all runs for a course with instructor eagerly loaded.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY r.startDate")
    List<CourseRun> findByCourseWithInstructorOrderByStartDate(@Param("course") Course course);
}
