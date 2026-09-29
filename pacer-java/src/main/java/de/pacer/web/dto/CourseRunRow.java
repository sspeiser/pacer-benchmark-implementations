package de.pacer.web.dto;

import de.pacer.domain.CourseRun;

/**
 * One row of the course-run list: the run plus per-run counts.
 */
public record CourseRunRow(CourseRun run, long testDateCount, long enrolledCount) {
}
