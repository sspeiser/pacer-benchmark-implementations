package de.pacer.web.dto;

import de.pacer.domain.*;
import de.pacer.service.ProgressService;

import java.time.LocalDateTime;
import java.util.List;

/**
 * Data transfer object for the student detail page.
 * Carries all information needed to render a read-only view of a participant's progress.
 */
public class StudentDetailDto {

    public record CourseRunInfo(
            Long id,
            String title,
            java.time.LocalDate startDate,
            java.time.LocalDate endDate,
            String status,
            int sequence
    ) {}

    public record UnitProgressInfo(
            int runningNumber,
            String title,
            String status, // "finished" or "in progress"
            LocalDateTime finishedAt  // null for in-progress
    ) {}

    public record TestSittingInfo(
            int testRunningNumber,
            String testTitle,
            java.time.LocalDate testDate,
            Boolean hasResult,     // null = awaiting result, true = result recorded
            Boolean attended,      // null when no result yet
            Double percentage,     // null when no result or not attended
            Boolean passed,        // null when no result yet
            String note
    ) {}

    public record Statistics(
            int courseRunsCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            int testsFailed,
            String nextUnit,
            String nextTest,
            ProgressService.ParticipantStatus overallStatus,
            int paceRuns,  // number of runs required by their pace
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead
    ) {}

    private final User user;
    private final String email;
    protected final String pace;
    protected final Statistics statistics;
    protected final List<CourseRunInfo> courseRuns;
    protected final List<UnitProgressInfo> unitProgress;
    protected final List<TestSittingInfo> testHistory;

    public StudentDetailDto(User user, String email, String pace, Statistics statistics,
                            List<CourseRunInfo> courseRuns, List<UnitProgressInfo> unitProgress,
                            List<TestSittingInfo> testHistory) {
        this.user = user;
        this.email = email;
        this.pace = pace;
        this.statistics = statistics;
        this.courseRuns = courseRuns;
        this.unitProgress = unitProgress;
        this.testHistory = testHistory;
    }

    public User getUser() { return user; }
    public String getEmail() { return email; }
    public String getPace() { return pace; }
    public Statistics getStatistics() { return statistics; }
    public List<CourseRunInfo> getCourseRuns() { return courseRuns; }
    public List<UnitProgressInfo> getUnitProgress() { return unitProgress; }
    public List<TestSittingInfo> getTestHistory() { return testHistory; }
}
