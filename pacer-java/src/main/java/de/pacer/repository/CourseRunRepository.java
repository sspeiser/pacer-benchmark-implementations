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

    // The instructor-menu entries (R1): one per Active run the signed-in user instructs.
    List<CourseRun> findByCourseAndInstructorAndStatusOrderByTitle(Course course, User instructor, String status);

    // Eagerly loads course so callers can check run.getCourse() without open-in-view;
    // course is otherwise LAZY and its session closes with findById.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course WHERE r.id = :id")
    Optional<CourseRun> findWithCourseById(@Param("id") Long id);

    // Also fetches the instructor so the list/edit pages can read it without open-in-view.
    @Query("SELECT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.instructor WHERE r.id = :id")
    Optional<CourseRun> findWithCourseAndInstructorById(@Param("id") Long id);

    // Semester DESC (SQLite sorts NULL last in DESC order, matching "unset sorts last"),
    // then study program, then course level, both ascending.
    @Query("SELECT r FROM CourseRun r LEFT JOIN FETCH r.instructor WHERE r.course = :course " +
           "ORDER BY r.semester DESC, r.studyProgram ASC, r.courseLevel ASC")
    List<CourseRun> findByCourseForList(@Param("course") Course course);
}
