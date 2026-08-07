package de.pacer.web.dto;

import java.time.LocalDateTime;

/**
 * One row showing a unit and whether it's finished or in progress.
 */
public record UnitProgressData(
        int unitNumber,
        String title,
        LocalDateTime finishDate  // null for in-progress units
) {}
