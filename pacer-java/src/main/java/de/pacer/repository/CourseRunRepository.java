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

    // Course-run list order: semester descending (newest first), then study
    // program ascending, then course level ascending; runs without a semester
    // (Needs review) sort last.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
            "ORDER BY CASE WHEN r.semester IS NULL OR r.semester = '' THEN 1 ELSE 0 END ASC, " +
            "r.semester DESC, r.studyProgram ASC, r.courseLevel ASC, r.id ASC")
    List<CourseRun> findByCourseForList(@Param("course") Course course);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Eagerly loads course and instructor so callers can render both without
    // open-in-view; both are otherwise LAZY and their session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);

    // Active runs of a course assigned to a given instructor, for the instructor
    // menu's per-run entries. Ordering is by start date, then id, for stability.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
            "AND r.status = 'active' AND r.instructor.id = :userId ORDER BY r.startDate ASC, r.id ASC")
    List<CourseRun> findActiveByInstructor(@Param("course") Course course, @Param("userId") Long userId);
}
