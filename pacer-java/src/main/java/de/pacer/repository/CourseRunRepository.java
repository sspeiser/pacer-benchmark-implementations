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

    /** Find all runs for a course, eagerly loading instructor too. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
            "(CASE WHEN r.semester IS NULL THEN '' ELSE r.semester END) DESC, " +
            "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
            "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseWithInstructorOrdered(@Param("course") Course course);

    /** Filter by status (stored lowercase). */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status ORDER BY " +
            "(CASE WHEN r.semester IS NULL THEN '' ELSE r.semester END) DESC, " +
            "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
            "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseAndStatusWithInstructorOrdered(@Param("course") Course course, @Param("status") String status);

    /** Filter by instructor and optionally status. */
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor = :instructor ORDER BY " +
            "(CASE WHEN r.semester IS NULL THEN '' ELSE r.semester END) DESC, " +
            "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
            "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseAndInstructorOrdered(@Param("course") Course course, @Param("instructor") Object instructor);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor = :instructor AND r.status = :status ORDER BY " +
            "(CASE WHEN r.semester IS NULL THEN '' ELSE r.semester END) DESC, " +
            "(CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END) ASC, " +
            "(CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END) ASC")
    List<CourseRun> findByCourseAndInstructorAndStatusOrdered(@Param("course") Course course, @Param("instructor") Object instructor, @Param("status") String status);
}
