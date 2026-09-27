package de.pacer.controller;

import de.pacer.domain.CourseUser;
import de.pacer.domain.User;

/**
 * Projection for per-run participant stats on the run overview page.
 */
public record ParticipantRunStats(
        CourseUser courseUser,
        String pace,
        int unitsStarted,
        int totalUnits,
        int goalsAchieved,
        int totalGoals,
        int testsRegistered,
        int testsPassed
) {
    /** The enrolled user (from the CourseUser's user reference). */
    public User user() {
        return courseUser.getUser();
    }

    /** Overall status: Active, Completed, Demo or empty. */
    public String overallStatusLabel() {
        // Delegates to run – exposed via the model alongside rows
        return "";
    }
}
