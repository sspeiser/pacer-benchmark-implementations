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

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "ORDER BY CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findForManagementByCourse(@Param("course") Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.instructor = :instructor AND r.status = 'active' ORDER BY r.startDate")
    List<CourseRun> findActiveByCourseAndInstructor(@Param("course") Course course, @Param("instructor") de.pacer.domain.User instructor);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);
}
