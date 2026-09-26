package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDate;
import java.util.List;
import java.util.Optional;

public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {
    List<CourseRun> findByCourseOrderByStartDate(Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find runs for a course, optionally filtered by status and instructor (scope="my runs")
    @Query(value = """
            SELECT DISTINCT r FROM CourseRun r
            LEFT JOIN FETCH r.instructor
            WHERE r.course = :course
            AND (:status IS NULL OR LOWER(r.status) = LOWER(:status))
            AND (:instructorId is null OR r.instructor.id = :instructorId)
            """)
    List<CourseRun> findByCourseWithFilters(
            @Param("course") Course course,
            @Param("status") String status,
            @Param("instructorId") Long instructorId);

    // Check if a run ended before a given date
    @Query("SELECT r FROM CourseRun r WHERE r.id = :id AND r.endDate < :date")
    Optional<CourseRun> findEndedBefore(@Param("id") Long id, @Param("date") LocalDate date);

    // Find all runs for status migration
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.status IS NULL OR r.status = ''")
    List<CourseRun> findByStatusNullEmpty();
}
