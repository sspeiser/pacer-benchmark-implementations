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

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find all runs by course, ordered by semester (desc), study program, course level
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseOrderBySemesterDesc(@Param("course") Course course);

    // Find runs by course and status
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status = :status ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusOrderBySemesterDesc(@Param("course") Course course, @Param("status") String status);

    // Find runs by course and instructor
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.instructor = :instructor ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorOrderBySemesterDesc(@Param("course") Course course, @Param("instructor") User instructor);

    // Find runs by course, status, and instructor
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.status = :status AND r.instructor = :instructor ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusAndInstructorOrderBySemesterDesc(@Param("course") Course course, @Param("status") String status, @Param("instructor") User instructor);
}
