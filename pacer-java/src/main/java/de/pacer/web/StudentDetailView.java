package de.pacer.web;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;
import de.pacer.domain.*;

public record StudentDetailView(
    User user,
    String pace,
    // Statistics
    int courseRunCount,
    int unitsStarted,
    int unitsCompleted,
    int totalUnits,
    int goalsAchieved,
    int totalGoals,
    int testsRegistered,
    int testsPassed,
    int totalTestFailures,
    Integer openFailures,
    Integer daysSinceLastAttended,
    boolean registeredAhead,
    Test nextTest,
    String overallStatusLabel,
    String overallStatusCssClass,

    // Course Runs
    List<CourseRunInfo> runs,

    // Unit Progress
    List<UnitProgressInfo> units,

    // Test History
    List<TestSittingInfo> testSittings
) {
    public record CourseRunInfo(
        String title,
        LocalDate startDate,
        LocalDate endDate,
        String status,
        int sequence
    ) {}

    public record UnitProgressInfo(
        int unitNumber,
        String title,
        boolean isFinished,
        LocalDateTime finishedAt
    ) {}

    public record TestSittingInfo(
        int testNumber,
        String testTitle,
        LocalDateTime date,
        boolean attended,
        Double percentage,
        Boolean passed,
        String note,
        boolean awaitingResult
    ) {}
}
