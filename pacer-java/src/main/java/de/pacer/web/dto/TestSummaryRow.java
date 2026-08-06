package de.pacer.web.dto;

import de.pacer.domain.Test;

/**
 * Summary row for a test in the next-test summary table on course run overview.
 */
public record TestSummaryRow(
        Test test,
        long upNext,      // how many participants have this as their next test
        long secondOrLaterTry  // of those, how many have failed this test before
) {}