package de.pacer.web.dto.studentdetail;

import de.pacer.domain.TestDate;

import java.time.LocalDateTime;

/**
 * Represents one test sitting (registration + result) in a student's detail page.
 */
public record TestSittingRow(
        int testRunningNumber,
        String testTitle,
        LocalDateTime testDateTime,
        // Result fields - all null if awaiting a result
        Boolean attended,
        Double percentage,
        Boolean passed,
        String notes,
        boolean hasResult
) {}
