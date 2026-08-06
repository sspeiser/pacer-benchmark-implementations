package de.pacer.web.dto;

import java.time.LocalDate;

/** Represents one test sitting (registration + optional result) for student detail display. */
public record TestSittingRow(
        int testNumber,
        String testTitle,
        LocalDate testDate,
        Boolean attended,        // null if no result yet
        Double score,            // null if no result or no score
        Boolean passed,          // null if no result or not graded
        String note,              // notes from result, null if none
        boolean awaitingResult   // true if registration has no result
) {}
