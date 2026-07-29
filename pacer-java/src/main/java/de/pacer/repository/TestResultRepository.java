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

    @Query("SELECT DISTINCT t.runningNumber FROM TestResult tr " +
           "JOIN tr.testRegistration treg " +
           "JOIN treg.test t " +
           "JOIN treg.testDate td " +
           "JOIN td.courseRun cr " +
           "JOIN cr.course c " +
           "WHERE treg.user = :user AND c.id = :courseId AND cr.status != 'demo' " +
           "AND tr.passed = true")
    List<Integer> findPassedTestNumbersByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT DISTINCT t.runningNumber FROM TestResult tr " +
           "JOIN tr.testRegistration treg " +
           "JOIN treg.test t " +
           "JOIN treg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE treg.user = :user AND cr.course.id = :courseId AND cr.status != 'demo'")
    List<Integer> findTestNumbersWithResultByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT tr FROM TestResult tr " +
           "JOIN tr.testRegistration treg " +
           "JOIN treg.test t " +
           "JOIN treg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE treg.user = :user AND t.runningNumber = :testNumber AND cr.course.id = :courseId AND cr.status != 'demo'")
    Optional<TestResult> findByUserAndTestNumberAndCourse(@Param("user") User user, @Param("testNumber") int testNumber, @Param("courseId") Long courseId);

    @Query("SELECT DISTINCT t.runningNumber FROM TestResult tr " +
           "JOIN tr.testRegistration treg " +
           "JOIN treg.test t " +
           "JOIN treg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE treg.user = :user AND cr.course.id = :courseId AND cr.status != 'demo' " +
           "AND tr.attended = true AND tr.passed = false " +
           "AND t.runningNumber NOT IN (" +
           "  SELECT DISTINCT t2.runningNumber FROM TestResult tr2 " +
           "  JOIN tr2.testRegistration treg2 " +
           "  JOIN treg2.test t2 " +
           "  JOIN treg2.testDate td2 " +
           "  JOIN td2.courseRun cr2 " +
           "  WHERE treg2.user = :user AND cr2.course.id = :courseId AND cr2.status != 'demo' " +
           "  AND tr2.passed = true" +
           ")")
    List<Integer> findFailedTestNumbersByUserAndCourse(@Param("user") User user, @Param("courseId") Long courseId);

    @Query("SELECT tr FROM TestResult tr " +
           "JOIN tr.testRegistration treg " +
           "JOIN treg.test t " +
           "JOIN treg.testDate td " +
           "JOIN td.courseRun cr " +
           "WHERE treg.user = :user AND cr.course.id = :courseId AND cr.status != 'demo'")
    List<TestResult> findByUserAndCourseWithDetails(@Param("user") User user, @Param("courseId") Long courseId);
}
