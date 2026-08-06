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

    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND (:status IS NULL OR r.status = :status)")
    List<CourseRun> findByCourseAndStatus(@Param("course") Course course, @Param("status") de.pacer.domain.CourseRunStatus status);

    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND (:status IS NULL OR r.status = :status) " +
           "ORDER BY r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") de.pacer.domain.CourseRunStatus status);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);
}
