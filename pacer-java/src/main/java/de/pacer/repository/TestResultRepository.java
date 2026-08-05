package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    // Count registrations with an attended result (attended=true) for a user in a given run.
    @Query("SELECT COUNT(tr) FROM TestRegistration tr WHERE tr.user = :user "
            + "AND tr.testDate.courseRun.id = :courseRunId "
            + "AND EXISTS (SELECT 1 FROM TestResult trr WHERE trr.testRegistration = tr AND trr.attended = true)")
    long countAttendedByUserAndCourseRunId(@Param("user") User user, @Param("courseRunId") Long courseRunId);

    // Count registrations with an attended result (attended=true) for a user across all runs of a course.
    @Query("SELECT COUNT(tr) FROM TestRegistration tr WHERE tr.user = :user "
            + "AND tr.test.course.id = :courseId "
            + "AND EXISTS (SELECT 1 FROM TestResult trr WHERE trr.testRegistration = tr AND trr.attended = true)")
    long countAttendedByUserAndCourseId(@Param("user") User user, @Param("courseId") Long courseId);
}
