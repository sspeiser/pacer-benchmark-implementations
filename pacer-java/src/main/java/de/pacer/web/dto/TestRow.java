package de.pacer.web.dto;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;
import de.pacer.service.ProgressService;

import java.time.LocalDateTime;

public record TestRow(
        Test test,
        TestRegistration registration,
        TestResult result,
        LocalDateTime dueDate,
        ProgressService.TestStatus status
) {}
