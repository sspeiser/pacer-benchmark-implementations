package de.pacer.web.dto;

import de.pacer.domain.Unit;
import de.pacer.domain.UnitProgress;
import de.pacer.service.ProgressService;

import java.time.LocalDateTime;

public record UnitRow(
        Unit unit,
        UnitProgress progress,
        LocalDateTime dueDate,
        ProgressService.UnitStatus status
) {}
