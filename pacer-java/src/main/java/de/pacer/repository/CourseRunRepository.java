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

    // Eagerly loads the (optional) assigned instructor so the list can show the
    // username and filter by scope without open-in-view.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course")
    List<CourseRun> findByCourseWithInstructor(@Param("course") Course course);

    // Active runs the given user is the assigned instructor of — drives the per-run
    // menu entries in the instructor sidebar.
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.instructor = :instructor "
            + "AND lower(r.status) = 'active' ORDER BY r.startDate")
    List<CourseRun> findActiveByCourseAndInstructor(@Param("course") Course course,
                                                    @Param("instructor") de.pacer.domain.User instructor);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithInstructorAndCourseById(@Param("id") Long id);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);
}
