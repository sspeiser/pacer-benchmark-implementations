package de.pacer.web.dto;

import de.pacer.domain.Test;
import de.pacer.domain.TestRegistration;
import de.pacer.domain.TestResult;

import java.time.LocalDate;

/** Represents one test sitting (registration + optional result) for the student detail page. */
public record StudentSitting(
        Test test,
        LocalDate testDate,
        Boolean attended,
        Double percentage,
        Boolean passed,
        String notes,
        boolean awaitingResult
) {}
