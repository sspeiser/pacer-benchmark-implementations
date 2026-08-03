package de.pacer.repository;

import de.pacer.domain.CourseRun;
import de.pacer.domain.CourseRunEnrollment;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface CourseRunEnrollmentRepository extends JpaRepository<CourseRunEnrollment, Long> {
    Optional<CourseRunEnrollment> findByUserAndCourseRun(User user, CourseRun courseRun);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun WHERE e.user = :user AND e.courseRun.course.id = :courseId")
    List<CourseRunEnrollment> findByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);

    long countByCourseRun(CourseRun courseRun);

    List<CourseRunEnrollment> findByCourseRun(CourseRun courseRun);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run")
    List<CourseRunEnrollment> findByCourseRunWithUser(@Param("run") CourseRun run);

    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.id = :id")
    Optional<CourseRunEnrollment> findByIdWithUser(@Param("id") Long id);

    // Excludes staff-role users, per AGENTS.md: progression figures never include staff.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.user WHERE e.courseRun = :run AND e.user.isStaff = false")
    List<CourseRunEnrollment> findByCourseRunWithUserExcludingStaff(@Param("run") CourseRun run);

    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.courseRun = :run AND e.user.isStaff = false")
    long countByCourseRunExcludingStaff(@Param("run") CourseRun run);

    // A participant's "Course runs" count: enrollments across the whole course, excluding
    // Demo runs so a Demo-run enrollment never inflates a real run's overview.
    @Query("SELECT COUNT(e) FROM CourseRunEnrollment e WHERE e.user = :user AND e.courseRun.course.id = :courseId AND e.courseRun.status <> 'demo'")
    long countByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);

    // The runs a student's detail page lists: same Demo exclusion as the count above,
    // so the listed runs match the "Course runs" figure shown alongside them.
    @Query("SELECT e FROM CourseRunEnrollment e JOIN FETCH e.courseRun r WHERE e.user = :user AND r.course.id = :courseId AND r.status <> 'demo' ORDER BY r.startDate")
    List<CourseRunEnrollment> findByUserAndCourseIdExcludingDemoOrderByStartDate(@Param("user") User user, @Param("courseId") Long courseId);
}
