package de.pacer.web.dto;

import de.pacer.domain.Unit;
import de.pacer.domain.TestDate;
import de.pacer.service.ProgressService;

/** Data row for instructor's per-run participant overview. */
public record CourseRunOverviewRow(
        String displayName,
        String email,
        int unitsStarted,
        int unitsCompleted,
        int totalUnits,
        ProgressService.ParticipantStatus status,
        Unit nextUnit,
        TestDate nextTestDate,
        int failedTests
) {}
