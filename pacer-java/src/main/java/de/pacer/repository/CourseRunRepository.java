package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunStatus;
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
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    /** Find by course, sorted by semester DESC, studyProgram ASC, courseLevel ASC; null semesters last. */
    @Query("""
            SELECT r FROM CourseRun r JOIN FETCH r.course
            WHERE r.course = :course
            ORDER BY
                CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END,
                COALESCE(r.semester, 'zzzz') DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    /** Find by course with status filter and sorting. */
    @Query("""
            SELECT r FROM CourseRun r JOIN FETCH r.course
            WHERE r.course = :course AND r.status = :status
            ORDER BY
                CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END,
                COALESCE(r.semester, 'zzzz') DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseAndStatusSorted(
            @Param("course") Course course,
            @Param("status") CourseRunStatus status);

    /** Find runs assigned to a specific instructor for a course. */
    @Query("""
            SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.assignedInstructor
            WHERE r.course = :course AND r.assignedInstructor = :instructor
            ORDER BY
                CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END,
                COALESCE(r.semester, 'zzzz') DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseAndAssignedInstructor(
            @Param("course") Course course,
            @Param("instructor") User instructor);

    /** Find runs assigned to a specific instructor with status filter. */
    @Query("""
            SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.assignedInstructor
            WHERE r.course = :course AND r.assignedInstructor = :instructor AND r.status = :status
            ORDER BY
                CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END,
                COALESCE(r.semester, 'zzzz') DESC,
                COALESCE(r.studyProgram, '') ASC,
                COALESCE(r.courseLevel, '') ASC
            """)
    List<CourseRun> findByCourseAndAssignedInstructorAndStatusSorted(
            @Param("course") Course course,
            @Param("instructor") User instructor,
            @Param("status") CourseRunStatus status);
}
