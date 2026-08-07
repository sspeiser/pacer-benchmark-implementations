package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.Test;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestRepository extends JpaRepository<Test, Long> {
    @Query("SELECT t FROM Test t LEFT JOIN FETCH t.afterUnit WHERE t.course = :course ORDER BY t.runningNumber")
    List<Test> findByCourseOrderByRunningNumber(@Param("course") Course course);

    /**
     * Finds the ID of the lowest-numbered test in the course for which the user has no
     * recorded passing result (attended AND passed on any registration).
     * Uses native SQL and returns only the ID to avoid interfering with entity state.
     */
    @Query(value = "SELECT t.id FROM tests t WHERE t.course_id = :courseId " +
            "AND NOT EXISTS (" +
            "  SELECT 1 FROM test_results tr " +
            "  JOIN test_registrations tre ON tre.id = tr.test_registration_id " +
            "  WHERE tre.user_id = :userId " +
            "  AND tre.test_id = t.id " +
            "  AND tr.attended = 1 " +
            "  AND tr.passed = 1" +
            ") ORDER BY t.running_number LIMIT 1", nativeQuery = true)
    Optional<Long> findNextNotYetPassedTestIdByUserAndCourse(@Param("userId") Long userId,
                                                              @Param("courseId") Long courseId);
}
