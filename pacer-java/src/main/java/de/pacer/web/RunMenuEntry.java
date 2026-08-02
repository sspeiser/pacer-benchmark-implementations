package de.pacer.web;

import java.util.Objects;

/** DTO representing a course run for the instructor sidebar menu. */
public record RunMenuEntry(long id, String title) {

    @Override
    public boolean equals(Object o) {
        if (this == o) return true;
        if (!(o instanceof RunMenuEntry that)) return false;
        return Long.compare(this.id, that.id) == 0;
    }

    @Override
    public int hashCode() {
        return Objects.hash(id);
    }
}
