package de.pacer.web.dto;

import de.pacer.domain.CourseRun;

public record StudentRunRow(
        CourseRun run,
        int sequence
) {}
