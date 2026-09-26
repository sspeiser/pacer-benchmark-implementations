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
    
    // Find all runs for a course with new identity attributes (for sorting)
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseWithIdentityOrder(Course course);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find runs whose assigned instructor matches a given user, within a course
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course " +
           "WHERE r.course = :course AND r.instructor = :instructor ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructor(@Param("course") Course course, @Param("instructor") User instructor);

    // Find runs filtered by status
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course AND r.status = :status ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatus(@Param("course") Course course, @Param("status") String status);

    // Find runs filtered by both status and instructor
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course AND r.status = :status AND r.instructor = :instructor ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusAndInstructor(@Param("course") Course course, @Param("status") String status, @Param("instructor") User instructor);
}
