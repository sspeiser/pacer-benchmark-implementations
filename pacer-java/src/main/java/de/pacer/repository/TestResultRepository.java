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

    // Eagerly loads the registration so callers can group results by registration
    // without open-in-view; restricted to registrations whose test date belongs to a
    // non-Demo course run, matching findByUserAndCourseIdExcludingDemo in
    // TestRegistrationRepository.
    @Query("SELECT r FROM TestResult r JOIN FETCH r.testRegistration tr JOIN tr.testDate td JOIN td.courseRun cr " +
           "WHERE tr.user = :user AND tr.test.course.id = :courseId AND (cr.status IS NULL OR cr.status != 'demo')")
    List<TestResult> findByUserAndCourseIdExcludingDemo(@Param("user") User user, @Param("courseId") Long courseId);
}
