package de.pacer.repository;

import de.pacer.domain.Course;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.User;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    @Query("SELECT tr.test.id FROM TestResult r JOIN r.testRegistration tr " +
           "WHERE tr.user = :user AND tr.test.course = :course " +
           "AND r.attended = true AND r.passed = true")
    java.util.List<Long> findPassedTestIdsByUserAndCourse(@Param("user") User user,
                                                            @Param("course") Course course);
}
