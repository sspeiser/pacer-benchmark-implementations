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

    // Loads course AND assignedInstructor eagerly for list display
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.assignedInstructor WHERE r.course.id = :courseId ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseIdWithDetails(@Param("courseId") Long courseId);

    // Filter by status only
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.assignedInstructor WHERE r.course.id = :courseId AND r.status = :status ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseIdAndStatusWithDetails(@Param("courseId") Long courseId, @Param("status") String status);

    // Filter by assigned instructor only
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.assignedInstructor WHERE r.course.id = :courseId AND r.assignedInstructor.id = :instructorId ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseIdAndAssignedInstructorIdWithDetails(@Param("courseId") Long courseId, @Param("instructorId") Long instructorId);

    // Filter by both status and assigned instructor
    @Query("SELECT DISTINCT r FROM CourseRun r JOIN FETCH r.course LEFT JOIN FETCH r.assignedInstructor WHERE r.course.id = :courseId AND r.status = :status AND r.assignedInstructor.id = :instructorId ORDER BY r.startDate DESC")
    List<CourseRun> findByCourseIdAndStatusAndAssignedInstructorIdWithDetails(
            @Param("courseId") Long courseId,
            @Param("status") String status,
            @Param("instructorId") Long instructorId);
}
