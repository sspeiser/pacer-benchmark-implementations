package de.pacer.web.dto;

import de.pacer.domain.Test;
import de.pacer.domain.TestResult;

import java.time.LocalDateTime;

public record SittingRow(
        Test test,
        LocalDateTime testDate,
        TestResult result
) {}
