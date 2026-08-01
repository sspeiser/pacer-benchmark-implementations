package de.pacer.domain;

import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;

public enum CourseRunStatus {
    ACTIVE("Active"), COMPLETED("Completed"), DEMO("Demo");

    private final String displayValue;

    CourseRunStatus(String displayName) { this.displayValue = displayName; }

    public static CourseRunStatus fromString(String value) {
        if (value == null || value.isBlank()) return ACTIVE;
        try {
            return Enum.valueOf(CourseRunStatus.class, value);
        } catch (IllegalArgumentException e) {
            // If unknown value passed in UI form, default to ACTIVE or throw
            // The validation at the form level should prevent this before we reach here
            return ACTIVE;
        }
    }

    public String getDisplayName() { return displayValue; }

    @Override
    public String toString() {
        return name().toLowerCase();
    }
}
