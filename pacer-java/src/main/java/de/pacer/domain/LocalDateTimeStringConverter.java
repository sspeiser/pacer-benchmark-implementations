package de.pacer.domain;

import jakarta.persistence.AttributeConverter;
import jakarta.persistence.Converter;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;

/**
 * Stores every {@link LocalDateTime} attribute as a TEXT column.
 * <p>
 * The Hibernate SQLite community dialect delegates timestamp reads to the xerial
 * JDBC driver, which only accepts one fixed format ({@code yyyy-MM-dd HH:mm:ss.SSS}).
 * The shared seed script and the other Pacer implementations write ISO-8601
 * timestamps with microseconds and an offset (e.g. {@code 2026-07-09T19:32:48.870237+00:00}),
 * as well as SQLite {@code CURRENT_TIMESTAMP} values ({@code 2026-07-09 19:32:48}).
 * Reading those through the driver throws "Error parsing time stamp".
 * <p>
 * Persisting the value as a String bypasses the driver's timestamp parser and lets
 * us accept every format the ecosystem produces. Values are stored in UTC.
 */
@Converter(autoApply = true)
public class LocalDateTimeStringConverter implements AttributeConverter<LocalDateTime, String> {

    // Canonical write format: UTC, space-separated with microseconds (Django/SQLite style).
    private static final DateTimeFormatter WRITE =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss.SSSSSS");

    @Override
    public String convertToDatabaseColumn(LocalDateTime value) {
        return value == null ? null : value.format(WRITE);
    }

    @Override
    public LocalDateTime convertToEntityAttribute(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String s = raw.trim().replace(' ', 'T');
        // Offset-aware ISO, e.g. 2026-07-09T19:32:48.870237+00:00
        try {
            return OffsetDateTime.parse(s).withOffsetSameInstant(ZoneOffset.UTC).toLocalDateTime();
        } catch (Exception ignore) {
            // not offset-qualified
        }
        // Local ISO with optional fractional seconds, e.g. 2026-07-09T19:32:48[.870237]
        try {
            return LocalDateTime.parse(s);
        } catch (Exception ignore) {
            // not a full date-time
        }
        // Date only, e.g. 2026-07-09
        return LocalDate.parse(s).atStartOfDay();
    }
}
