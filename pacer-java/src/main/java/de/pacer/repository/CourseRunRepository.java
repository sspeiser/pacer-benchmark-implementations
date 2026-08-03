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
     * Eagerly loads course AND instructor so callers can access both without open-in-view.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);

    /**
     * Find all runs of a course, eagerly loading instructor, ordered by
     * semester DESC (NULL last), then studyProgram ASC, then courseLevel ASC.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    /**
     * Filter by status and order.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.status = :status " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") String status);

    /**
     * Find runs assigned to a specific instructor, ordered by identity attributes.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.instructor.id = :instructorId " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorIdSorted(@Param("course") Course course, @Param("instructorId") Long instructorId);

    /**
     * Filter by status and instructor.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.status = :status AND r.instructor.id = :instructorId " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndStatusAndInstructorIdSorted(
            @Param("course") Course course,
            @Param("status") String status,
            @Param("instructorId") Long instructorId);

    /**
     * Find runs that need migration (status is NULL or empty).
     */
    @Query("SELECT r FROM CourseRun r WHERE r.status IS NULL OR r.status = ''")
    List<CourseRun> findRunsMissingStatus();

    /**
     * Find active runs assigned to a specific instructor, ordered by identity attributes.
     */
    @Query("SELECT DISTINCT r FROM CourseRun r " +
           "LEFT JOIN FETCH r.instructor " +
           "WHERE r.course = :course AND r.status = 'active' AND r.instructor.id = :instructorId " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findActiveRunsByInstructorId(@Param("course") Course course, @Param("instructorId") Long instructorId);
}
