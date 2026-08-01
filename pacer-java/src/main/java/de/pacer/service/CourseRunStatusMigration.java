package de.pacer.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Brings pre-existing course runs into the identity/status shape.
 *
 * <p>Before this change a course run had only a title and dates. This migration
 * assigns every existing run a status: <em>Completed</em> if its scheduled
 * offering period has already ended (its end date is in the past), otherwise
 * <em>Active</em>. The rule is a pure function of the run's existing dates,
 * tied to no particular dataset.</p>
 *
 * <p>The four identity attributes — semester, study program, course level and
 * instructor — are deliberately left unset: the migration fabricates no value
 * and derives none from data that does not determine it. Every pre-existing run
 * therefore starts with a "Needs review" indicator until a person completes the
 * attributes through the edit form. The existing free-text title is untouched.</p>
 *
 * <p>The migration is idempotent: it only touches rows whose status is still
 * null, so re-running it (e.g. on the next application startup) changes nothing
 * observable. It works against a database that already holds data in the old
 * shape — that is the normal case it is built for — and it never alters,
 * re-grades, clamps or deletes any recorded result, registration, enrollment or
 * participant.</p>
 *
 * <p>Schema itself (the new columns) is handled by Hibernate's {@code ddl-auto=update};
 * this component only backfills data. If the status column is somehow absent it is
 * created here so the migration is self-sufficient.</p>
 */
@Component
public class CourseRunStatusMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunStatusMigration.class);

    private final JdbcTemplate jdbcTemplate;

    public CourseRunStatusMigration(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        ensureColumn("course_runs", "status", "varchar(255)");

        String today = LocalDate.now().toString();

        int completed = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'completed' WHERE status IS NULL AND end_date < ?", today);
        int active = jdbcTemplate.update(
                "UPDATE course_runs SET status = 'active' WHERE status IS NULL AND end_date >= ?", today);

        if (completed + active == 0) {
            log.info("Course runs already have statuses — migration is a no-op.");
        } else {
            log.info("Assigned status to {} pre-existing course run(s): {} completed, {} active.",
                    completed + active, completed, active);
        }
    }

    private void ensureColumn(String table, String column, String definition) {
        if (!columnExists(table, column)) {
            jdbcTemplate.execute("ALTER TABLE " + table + " ADD COLUMN " + column + " " + definition);
            log.info("Added missing column {}.{} ({})", table, column, definition);
        }
    }

    private boolean columnExists(String table, String column) {
        List<Map<String, Object>> columns = jdbcTemplate.queryForList("PRAGMA table_info(" + table + ")");
        return columns.stream().anyMatch(col -> column.equals(col.get("name")));
    }
}
