package de.pacer.web.dto;

import de.pacer.domain.CourseRun;
import de.pacer.domain.User;
import de.pacer.service.ProgressService;

import java.time.LocalDateTime;
import java.util.List;

/**
 * All data gathered for a student's detail page across their whole course history.
 */
public record StudentDetailData(
        User user,
        String pace,
        int courseRunCount,
        int unitsCompleted,
        int totalUnits,
        int testsPassed,
        int testsRegistered,
        ProgressService.ParticipantStatus status,
        int testFailures,
        Integer openFailures,
        Integer daysSinceLastAttended,
        boolean registeredAhead,
        String nextTest,
        List<CourseRunEnrollmentData> courseRuns,
        List<UnitProgressData> finishedUnits,
        List<UnitProgressData> inProgressUnits,
        List<TestSittingData> testHistory
) {}
