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
     * Eagerly loads both course and instructor for use outside the persistence context.
     */
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);

    /**
     * Fetch runs for a course, eagerly loading the instructor reference so that
     * the LAZY User association is available outside the persistence context.
     */
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseWithInstructorOrderByIdentity(@Param("course") Course course);

    /**
     * Filter by status (statusFilter is ignored when null/empty → returns all).
     */
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND (:statusFilter IS NULL OR :statusFilter = '' OR r.status = :statusFilter) " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndOptionalStatus(
            @Param("course") Course course,
            @Param("statusFilter") String statusFilter);

    /**
     * My-runs filter: only runs assigned to a given instructor user.
     */
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND r.instructor = :instructorUser " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructor(
            @Param("course") Course course,
            @Param("instructorUser") de.pacer.domain.User instructorUser);

    /**
     * My-runs filter combined with status filter.
     */
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course " +
           "LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "AND r.instructor = :instructorUser " +
           "AND (:statusFilter IS NULL OR :statusFilter = '' OR r.status = :statusFilter) " +
           "ORDER BY CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "r.studyProgram ASC, " +
           "r.courseLevel ASC")
    List<CourseRun> findByCourseAndInstructorAndOptionalStatus(
            @Param("course") Course course,
            @Param("instructorUser") de.pacer.domain.User instructorUser,
            @Param("statusFilter") String statusFilter);
}
