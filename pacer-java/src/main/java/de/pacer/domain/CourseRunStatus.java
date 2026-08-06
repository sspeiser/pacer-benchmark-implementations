package de.pacer.domain;

public enum CourseRunStatus {
    active("Active"),
    completed("Completed"),
    demo("Demo");

    private final String label;

    CourseRunStatus(String label) {
        this.label = label;
    }

    public String getLabel() {
        return label;
    }
}
