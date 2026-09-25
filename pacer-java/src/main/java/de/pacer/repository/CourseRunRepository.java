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

    // Find all runs for a course, optionally filtered by status
    // Join fetch both course and instructor since open-in-view is false
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "COALESCE(r.studyProgram, 'zzz') ASC, " +
           "COALESCE(r.courseLevel, 'zzz') ASC")
    List<CourseRun> findByCourseSorted(@Param("course") Course course);

    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "COALESCE(r.studyProgram, 'zzz') ASC, " +
           "COALESCE(r.courseLevel, 'zzz') ASC")
    List<CourseRun> findByCourseAndStatusSorted(@Param("course") Course course, @Param("status") String status);

    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.instructor.id = :instructorId ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "COALESCE(r.studyProgram, 'zzz') ASC, " +
           "COALESCE(r.courseLevel, 'zzz') ASC")
    List<CourseRun> findByCourseAndInstructorSorted(@Param("course") Course course, @Param("instructorId") Long instructorId);

    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.course = :course AND r.status = :status AND r.instructor.id = :instructorId ORDER BY " +
           "CASE WHEN r.semester IS NULL THEN 'zzz' ELSE r.semester END DESC, " +
           "COALESCE(r.studyProgram, 'zzz') ASC, " +
           "COALESCE(r.courseLevel, 'zzz') ASC")
    List<CourseRun> findByCourseAndStatusAndInstructorSorted(
            @Param("course") Course course,
            @Param("status") String status,
            @Param("instructorId") Long instructorId);
}
