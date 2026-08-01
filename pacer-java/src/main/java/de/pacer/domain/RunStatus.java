package de.pacer.domain;

/**
 * Status of a course run: Active, Completed, or Demo.
 */
public enum RunStatus {
    ACTIVE("Active"),
    COMPLETED("Completed"),
    DEMO("Demo");

    private final String displayName;

    RunStatus(String displayName) {
        this.displayName = displayName;
    }

    public String getDisplayName() {
        return displayName;
    }
}
