package de.pacer.web.dto;

import java.time.LocalDate;

/**
 * One row showing a course run the student is enrolled in.
 */
public record CourseRunEnrollmentData(
        String title,
        LocalDate startDate,
        LocalDate endDate,
        String status,
        int sequence
) {}
