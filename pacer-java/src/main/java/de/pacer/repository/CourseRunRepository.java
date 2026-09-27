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

    // Eagerly loads course AND instructor so callers can work with both after transaction ends
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseWithInstructorOrderByIdentity(@Param("course") Course course);

    // Filtered by status 
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND LOWER(r.status) = LOWER(:status) ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseAndStatusWithInstructor(@Param("course") Course course, @Param("status") String status);

    // Filtered by status AND instructor 
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor = :instructor ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseAndInstructorWithInstructor(@Param("course") Course course, @Param("instructor") Object instructor);

    // Filtered by status AND instructor 
    @Query("SELECT DISTINCT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course AND LOWER(r.status) = LOWER(:status) AND r.instructor = :instructor ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "CASE WHEN r.studyProgram IS NULL THEN '' ELSE r.studyProgram END ASC, " +
           "CASE WHEN r.courseLevel IS NULL THEN '' ELSE r.courseLevel END ASC")
    List<CourseRun> findByCourseAndStatusAndInstructor(@Param("course") Course course, @Param("status") String status, @Param("instructor") Object instructor);

    // Idempotent migration: for each run without a status value (null in DB before migration), 
    // set it based on end_date. This query finds runs that haven't been migrated yet.
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND (r.status IS NULL OR r.status = '')")
    List<CourseRun> findUnmigratedByCourse(@Param("course") Course course);

    // Find runs with status matching, ignoring null handling above - for filtering purposes
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND LOWER(r.status) LIKE LOWER(CONCAT('%', :statusKey, '%'))")
    List<CourseRun> findByCourseAndStatusLike(@Param("course") Course course, @Param("statusKey") String statusKey);
}
