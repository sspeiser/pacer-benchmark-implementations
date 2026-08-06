package de.pacer.domain;

public enum CourseRunStatus {
    ACTIVE("Active"),
    COMPLETED("Completed"),
    DEMO("Demo");

    private final String displayLabel;

    CourseRunStatus(String displayLabel) {
        this.displayLabel = displayLabel;
    }

    public String displayLabel() {
        return displayLabel;
    }

    /** Return the CSS class for the status badge. */
    public String cssClass() {
        return "status-" + switch (this) {
            case ACTIVE -> "green";
            case COMPLETED -> "blue";
            case DEMO -> "yellow";
        };
    }

    /** Parse from lowercase form used in forms. */
    public static CourseRunStatus fromLower(String value) {
        if (value == null) return null;
        return switch (value.toLowerCase()) {
            case "active" -> ACTIVE;
            case "completed" -> COMPLETED;
            case "demo" -> DEMO;
            default -> null;
        };
    }
}
