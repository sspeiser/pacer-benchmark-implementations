package de.pacer.web.dto;

import de.pacer.domain.Test;

/** Summary row for a single test in the next-test summary table on the run overview. */
public record NextTestSummaryRow(
        Test test,
        int upNext,
        int secondOrLaterTry
) {}
