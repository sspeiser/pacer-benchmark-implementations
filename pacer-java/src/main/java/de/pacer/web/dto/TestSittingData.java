package de.pacer.web.dto;

import java.time.LocalDateTime;

/**
 * One row in the test history table — one registration (a "sitting"), with its recorded result if any.
 */
public record TestSittingData(
        int testNumber,
        String testTitle,
        LocalDateTime testDate,
        Boolean attended,       // null = no result yet (awaiting)
        Double score,           // percentage; null = no result yet
        Boolean passed,         // true/false from recording; null = no result yet
        String note             // any note recorded; can be null or empty
) {}
