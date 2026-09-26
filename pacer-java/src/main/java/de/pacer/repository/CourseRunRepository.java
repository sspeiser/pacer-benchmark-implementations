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

    // For the list: all runs of a course, sorted by semester desc (nulls last), studyProgram asc, courseLevel asc
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course " +
           "ORDER BY CASE WHEN r.semester IS NULL OR TRIM(r.semester) = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "COALESCE(r.studyProgram, '') ASC, " +
           "COALESCE(r.courseLevel, '') ASC")
    List<CourseRun> findByCourseWithIdentitySort(@Param("course") Course course);

    // Filtered by status (case-insensitive), same sort order
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND LOWER(r.status) = LOWER(:status) " +
           "ORDER BY CASE WHEN r.semester IS NULL OR TRIM(r.semester) = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "COALESCE(r.studyProgram, '') ASC, " +
           "COALESCE(r.courseLevel, '') ASC")
    List<CourseRun> findByCourseAndStatusWithIdentitySort(@Param("course") Course course, @Param("status") String status);

    // Scoped to instructor (assigned instructor = user)
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course AND r.instructor = :instructor " +
           "ORDER BY CASE WHEN r.semester IS NULL OR TRIM(r.semester) = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "COALESCE(r.studyProgram, '') ASC, " +
           "COALESCE(r.courseLevel, '') ASC")
    List<CourseRun> findByCourseAndInstructorWithIdentitySort(@Param("course") Course course, @Param("instructor") User instructor);

    // Filtered by status and instructor (scoped)
    @Query("SELECT r FROM CourseRun r WHERE r.course = :course " +
           "AND LOWER(r.status) = LOWER(:status) AND r.instructor = :instructor " +
           "ORDER BY CASE WHEN r.semester IS NULL OR TRIM(r.semester) = '' THEN 1 ELSE 0 END, " +
           "r.semester DESC NULLS LAST, " +
           "COALESCE(r.studyProgram, '') ASC, " +
           "COALESCE(r.courseLevel, '') ASC")
    List<CourseRun> findByCourseAndStatusAndInstructorWithIdentitySort(
            @Param("course") Course course,
            @Param("status") String status,
            @Param("instructor") User instructor);

    // Count test dates for a run
    @Query("SELECT COUNT(td) FROM TestDate td WHERE td.courseRun = :run")
    long countTestDatesByCourseRun(@Param("run") CourseRun run);

    // Find instructor candidates: staff users + course instructors
    @Query("SELECT DISTINCT u FROM User u WHERE (u.isStaff = true OR EXISTS " +
           "(SELECT 1 FROM CourseUser cu WHERE cu.user = u AND cu.course = :course AND cu.isInstructor = true)) " +
           "ORDER BY u.username ASC")
    List<User> findInstructorCandidatesForCourse(@Param("course") Course course);

    // Set status for pre-existing runs during migration (used by migration code)
    @Query("UPDATE CourseRun r SET r.status = :status WHERE r.id = :id AND r.status IS NULL OR TRIM(r.status) = ''")
    int setInitialStatusIfNull(@Param("id") Long id, @Param("status") String status);
}
