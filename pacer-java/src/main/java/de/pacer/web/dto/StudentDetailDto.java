package de.pacer.web.dto;

import de.pacer.domain.*;
import de.pacer.service.ProgressService;
import java.time.LocalDateTime;
import java.util.List;

public record StudentDetailDto(
    User user,
    String pace,
    ProgressService.ParticipantOverviewRow stats,
    List<EnrolledRunView> enrolledRuns,
    List<UnitProgressView> unitProgress,
    List<TestSittingView> testHistory,
    Test nextTest
) {
    public record EnrolledRunView(
        String title,
        LocalDateTime startDate,
        LocalDateTime endDate,
        String status,
        int sequence
    ) {}

    public record UnitProgressView(
        int unitNumber,
        String title,
        boolean finished,
        LocalDateTime finishedAt
    ) {}

    public record TestSittingView(
        int testNumber,
        String testTitle,
        LocalDateTime date,
        Boolean attended,
        Double percentage,
        Boolean passed,
        String note,
        boolean awaitingResult
    ) {}
}

