package de.pacer.web.dto;

import de.pacer.domain.Unit;

import java.time.LocalDateTime;

public record StudentUnitRow(
        Unit unit,
        boolean finished,
        LocalDateTime finishedAt
) {}
