package de.pacer.repository;

import de.pacer.domain.*;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface TestResultRepository extends JpaRepository<TestResult, Long> {
    Optional<TestResult> findByTestRegistration(TestRegistration testRegistration);

    // Find next not yet passed test for user in course - returns first (by runningNumber) where 
    // the result does NOT indicate a pass (either null or attended=false or passed=null/false)
    @Query("SELECT tr.test FROM TestRegistration tr " +
            "JOIN FETCH tr.test t JOIN FETCH tr.user u WHERE u.email = :email AND crId IN (:courseRunIds)")
    List<TestResult.StatusAndTest> findNextNotYetPassed(@Param("email") String email, @Param("courseRunIds") Long[] courseRunIds);

    
}
