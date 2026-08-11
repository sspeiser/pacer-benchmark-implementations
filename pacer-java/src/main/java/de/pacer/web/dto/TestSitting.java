package de.pacer.web.dto;

import java.time.LocalDate;

/** One test sitting (registration + optional result) for the student detail page. */
public record TestSitting(
        int testNumber,
        String testTitle,
        LocalDate testDate,
        Boolean attended,
        Double percentage,
        Boolean passed,
        String notes
) {}
