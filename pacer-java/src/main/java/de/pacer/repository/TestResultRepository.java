package de.pacer.repository;

import de.pacer.domain.Course;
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

    // All of a participant's results for a course, with the registration, test and
    // run eagerly loaded so callers can inspect them without an open session.
    @Query("SELECT r FROM TestResult r JOIN FETCH r.testRegistration tr JOIN FETCH tr.test " +
           "JOIN FETCH tr.testDate td JOIN FETCH td.courseRun " +
           "WHERE tr.user = :user AND tr.test.course = :course")
    List<TestResult> findWithRegistrationForUserAndCourse(@Param("user") User user, @Param("course") Course course);
}
