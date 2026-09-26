package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunStatus;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.LocalDate;
import java.util.List;
import java.util.Optional;

public interface CourseRunRepository extends JpaRepository<CourseRun, Long> {
    List<CourseRun> findByCourseOrderByStartDate(Course course);
    List<CourseRun> findByCourseAndEnrollmentOpenTrue(Course course);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Find all runs for a course, sorted by semester DESC, then studyProgram ASC, then courseLevel ASC
    // Includes eager fetch of course to prevent LazyInitializationException
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course " +
           "ORDER BY r.semester DESC NULLS LAST, r.studyProgram ASC NULLS LAST, r.courseLevel ASC NULLS LAST")
    List<CourseRun> findByCourseOrderByIdentityFields(@Param("course") Course course);

    // Find runs for a course with optional status filter, sorted by identity fields
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course " +
           "AND (:status IS NULL OR r.status = :status) " +
           "ORDER BY r.semester DESC NULLS LAST, r.studyProgram ASC NULLS LAST, r.courseLevel ASC NULLS LAST")
    List<CourseRun> findByCourseAndOptionalStatusOrderByIdentityFields(
            @Param("course") Course course,
            @Param("status") CourseRunStatus status);

    // Find only "scope-active" runs (Active or Demo) for a course
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course " +
           "AND (r.status = 'Active' OR r.status = 'Demo') " +
           "ORDER BY r.semester DESC NULLS LAST, r.studyProgram ASC NULLS LAST, r.courseLevel ASC NULLS LAST")
    List<CourseRun> findByCourseAndStatusInActiveOrDemoOrderByIdentityFields(@Param("course") Course course);

    // Find runs needing review (any identity field is null or blank)
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.course = :course " +
           "AND (r.semester IS NULL OR r.semester = '' OR r.studyProgram IS NULL OR r.studyProgram = '' OR r.courseLevel IS NULL OR r.courseLevel = '') " +
           "ORDER BY r.semester DESC NULLS LAST, r.studyProgram ASC NULLS LAST, r.courseLevel ASC NULLS LAST")
    List<CourseRun> findByCourseAndNeedsReviewOrderByIdentityFields(@Param("course") Course course);

    // Count runs by status for a given course
    long countByCourseAndStatus(Course course, CourseRunStatus status);
}
