package de.pacer.domain;

import jakarta.persistence.AttributeConverter;
import jakarta.persistence.Converter;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;

/**
 * Stores every {@link LocalDate} attribute as a TEXT column ({@code YYYY-MM-DD}).
 * <p>
 * Same rationale as {@link LocalDateTimeStringConverter}: the Hibernate SQLite
 * community dialect's date parser only accepts one fixed timestamp pattern and
 * throws "Error parsing date" on a bare {@code YYYY-MM-DD} value such as the
 * ones written by the shared seed script and the other Pacer implementations.
 */
@Converter(autoApply = true)
public class LocalDateStringConverter implements AttributeConverter<LocalDate, String> {

    @Override
    public String convertToDatabaseColumn(LocalDate value) {
        return value == null ? null : value.toString();
    }

    @Override
    public LocalDate convertToEntityAttribute(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String s = raw.trim();
        try {
            return LocalDate.parse(s);
        } catch (Exception ignore) {
            // not a bare date
        }
        try {
            return OffsetDateTime.parse(s.replace(' ', 'T')).withOffsetSameInstant(ZoneOffset.UTC).toLocalDate();
        } catch (Exception ignore) {
            // not offset-qualified
        }
        return LocalDate.parse(s.replace(' ', 'T').split("T")[0]);
    }
}
