package de.pacer.web.dto;

import de.pacer.domain.Test;

import java.time.LocalDate;

public record StudentTestSittingRow(
        Test test,
        LocalDate testDate,
        boolean hasResult,
        Boolean attended,
        Double percentage,
        Boolean passed,
        String notes
) {}
