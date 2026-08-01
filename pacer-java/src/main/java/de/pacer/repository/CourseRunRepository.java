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

    // Eagerly loads the (nullable) instructor so the list can render its username.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    /** Returns all runs with enrollment open and Active status, ordered by start date. */
    default List<CourseRun> getActiveRunsOrderedByStartDate(Course course) {
        return this.findByCourseAndEnrollmentOpenTrueOrderByStartDate(course).stream()
                .filter(r -> "active".equalsIgnoreCase(r.getStatus()))
                .toList();
    }

    // Eagerly loads course (and the nullable instructor) so callers can read them.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    /** Returns all runs with enrollment open, ordered by start date (for Active + other statuses). */
    List<CourseRun> findByCourseAndEnrollmentOpenTrueOrderByStartDate(Course course);
}