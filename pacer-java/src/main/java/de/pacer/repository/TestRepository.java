package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.Test;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestRepository extends JpaRepository<Test, Long> {
    @Query("SELECT t FROM Test t LEFT JOIN FETCH t.afterUnit WHERE t.course = :course ORDER BY t.runningNumber")
    List<Test> findByCourseOrderByRunningNumber(@Param("course") Course course);

    /** Return the lowest-numbered test for this course that does NOT have a passing result yet. */
    @Query("SELECT MIN(t.runningNumber) FROM Test t WHERE t.course = :course "
            + "AND NOT EXISTS ("
            + "  SELECT 1 FROM TestResult tr2 JOIN tr2.testRegistration trReg "
            + "  WHERE trReg.user = :user AND trReg.test = t AND tr2.passed = true)")
    Integer findNextNotPassedRunningNumber(@Param("course") Course course, @Param("user") User user);

    /** Find test by course and running number. */
    Optional<Test> findByCourseAndRunningNumber(Course course, int runningNumber);
}
