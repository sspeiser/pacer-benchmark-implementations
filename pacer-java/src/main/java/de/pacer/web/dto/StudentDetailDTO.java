package de.pacer.web.dto;

import de.pacer.domain.CourseRun;
import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.domain.Unit;
import de.pacer.domain.User;
import de.pacer.service.ProgressService;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;

/**
 * View model for the instructor-facing student detail page.
 */
public class StudentDetailDTO {

    public record CourseRunInfo(CourseRun run, int sequence) {}

    public record UnitProgressItem(Unit unit, boolean finished, LocalDateTime finishedAt) {}

    public record TestSitting(
            TestRegistration registration,
            TestResult result,
            LocalDate testDate,
            int testRunningNumber,
            String testTitle
    ) {}

    private final User user;
    private final String pace;
    private final ProgressService.ParticipantStatus overallStatus;
    private final int courseRunsCount;
    private final int unitsStarted;
    private final int unitsCompleted;
    private final int totalUnits;
    private final int testsRegistered;
    private final int testsCompleted;
    private final int totalFailedSittings;
    private final Integer openFailures;
    private final Integer daysSinceLastAttended;
    private final boolean hasUpcomingRegistration;
    private final Test nextTest;
    private final List<CourseRunInfo> courseRuns;
    private final List<UnitProgressItem> finishedUnits;
    private final List<UnitProgressItem> inProgressUnits;
    private final List<TestSitting> testSittings;

    public StudentDetailDTO(User user, String pace, ProgressService.ParticipantStatus overallStatus,
                            int courseRunsCount, int unitsStarted, int unitsCompleted, int totalUnits,
                            int testsRegistered, int testsCompleted, int totalFailedSittings,
                            Integer openFailures, Integer daysSinceLastAttended,
                            boolean hasUpcomingRegistration, Test nextTest,
                            List<CourseRunInfo> courseRuns,
                            List<UnitProgressItem> finishedUnits,
                            List<UnitProgressItem> inProgressUnits,
                            List<TestSitting> testSittings) {
        this.user = user;
        this.pace = pace;
        this.overallStatus = overallStatus;
        this.courseRunsCount = courseRunsCount;
        this.unitsStarted = unitsStarted;
        this.unitsCompleted = unitsCompleted;
        this.totalUnits = totalUnits;
        this.testsRegistered = testsRegistered;
        this.testsCompleted = testsCompleted;
        this.totalFailedSittings = totalFailedSittings;
        this.openFailures = openFailures;
        this.daysSinceLastAttended = daysSinceLastAttended;
        this.hasUpcomingRegistration = hasUpcomingRegistration;
        this.nextTest = nextTest;
        this.courseRuns = courseRuns;
        this.finishedUnits = finishedUnits;
        this.inProgressUnits = inProgressUnits;
        this.testSittings = testSittings;
    }

    public User getUser() { return user; }
    public String getPace() { return pace; }
    public ProgressService.ParticipantStatus getOverallStatus() { return overallStatus; }
    public int getCourseRunsCount() { return courseRunsCount; }
    public int getUnitsStarted() { return unitsStarted; }
    public int getUnitsCompleted() { return unitsCompleted; }
    public int getTotalUnits() { return totalUnits; }
    public int getTestsRegistered() { return testsRegistered; }
    public int getTestsCompleted() { return testsCompleted; }
    public int getTotalFailedSittings() { return totalFailedSittings; }
    public Integer getOpenFailures() { return openFailures; }
    public Integer getDaysSinceLastAttended() { return daysSinceLastAttended; }
    public boolean isHasUpcomingRegistration() { return hasUpcomingRegistration; }
    public Test getNextTest() { return nextTest; }
    public List<CourseRunInfo> getCourseRuns() { return courseRuns; }
    public List<UnitProgressItem> getFinishedUnits() { return finishedUnits; }
    public List<UnitProgressItem> getInProgressUnits() { return inProgressUnits; }
    public List<TestSitting> getTestSittings() { return testSittings; }
}
