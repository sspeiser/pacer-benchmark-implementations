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
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // For sorting/filtered listing: semester DESC, studyProgram ASC, courseLevel ASC;
    // runs with null semester sort last. Loads instructor eagerly.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
           "WHERE r.course.id = :courseId ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, ''), " +
           "COALESCE(r.courseLevel, '')")
    List<CourseRun> findByCourseWithSortAndInstructor(@Param("courseId") Long courseId);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
           "WHERE r.course.id = :courseId AND r.status = :status ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, ''), " +
           "COALESCE(r.courseLevel, '')")
    List<CourseRun> findByCourseAndStatusWithSort(@Param("courseId") Long courseId, @Param("status") String status);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
           "WHERE r.course.id = :courseId AND r.status = :status AND r.instructor.id = :instructorId ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, ''), " +
           "COALESCE(r.courseLevel, '')")
    List<CourseRun> findByCourseAndStatusAndInstructor(@Param("courseId") Long courseId, @Param("status") String status, @Param("instructorId") Long instructorId);

    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor " +
           "WHERE r.course.id = :courseId AND r.instructor.id = :instructorId ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 1 ELSE 0 END, " +
           "r.semester DESC, " +
           "COALESCE(r.studyProgram, ''), " +
           "COALESCE(r.courseLevel, '')")
    List<CourseRun> findByCourseAndInstructorWithSort(@Param("courseId") Long courseId, @Param("instructorId") Long instructorId);
}
