package de.pacer.repository;

import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    /** Find all test registrations for a user in non-demo runs of the given course where they have an enrollment. */
    @Query("SELECT tr FROM TestRegistration tr " +
            "JOIN tr.testDate td JOIN tr.test t " +
            "WHERE tr.user = :user AND t.course.id = :courseId " +
            "AND td.courseRun.status != 'demo' " +
            "AND EXISTS (SELECT 1 FROM CourseRunEnrollment cre " +
            "WHERE cre.user = :user AND cre.courseRun = td.courseRun)")
    List<TestRegistration> findRegistrationsInNonDemoRuns(@Param("user") User user, @Param("courseId") Long courseId);
}
