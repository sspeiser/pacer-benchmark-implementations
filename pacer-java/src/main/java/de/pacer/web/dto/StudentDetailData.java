package de.pacer.web.dto;

import de.pacer.domain.*;
import de.pacer.service.ProgressService;

import java.time.LocalDateTime;
import java.util.List;

/** All data needed to render the student detail page. */
public record StudentDetailData(
        User user,
        CourseUser courseUser,
        ProgressService.ParticipantOverviewRow overviewRow,
        List<EnrolledRunDto> enrolledRuns,
        List<UnitProgressDto> finishedUnits,
        List<UnitProgressDto> inProgressUnits,
        List<TestSittingDto> testSittings
) {
    public record EnrolledRunDto(
            CourseRun run,
            int sequence
    ) {}

    public record UnitProgressDto(
            Unit unit,
            LocalDateTime finishedAt,
            LocalDateTime startedAt
    ) {}

    public record TestSittingDto(
            Test test,
            TestDate testDate,
            TestRegistration registration,
            TestResult result
    ) {}
}
