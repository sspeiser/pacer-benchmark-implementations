package de.pacer.web.dto.studentdetail;

import de.pacer.domain.Unit;

import java.time.LocalDateTime;

/**
 * Represents one unit entry in a student's detail page.
 */
public record UnitProgressRow(
        Unit unit,
        LocalDateTime startedAt,
        LocalDateTime finishedAt,
        boolean isFinished
) {}
