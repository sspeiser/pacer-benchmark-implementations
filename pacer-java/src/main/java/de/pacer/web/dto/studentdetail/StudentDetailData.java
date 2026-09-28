package de.pacer.web.dto.studentdetail;

import de.pacer.domain.*;
import de.pacer.service.ProgressService;

import java.util.List;

/**
 * Contains all data needed to render a student detail page.
 */
public record StudentDetailData(
        // The student user
        User user,
        
        // Statistics section
        String pace,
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
        ProgressService.ParticipantStatus status,
        int courseRunsCount,
        Test nextTest,
        
        // Course runs section - list of enrollments with run details
        List<CourseRunEnrollment> enrollments,
        
        // Unit progress section
        List<UnitProgressRow> unitProgress,
        
        // Test history section
        List<TestSittingRow> testSittings
) {}
