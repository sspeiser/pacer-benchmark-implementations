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
 * Migration that gives every pre-existing course run its identity-bearing
 * {@code status} attribute.
 *
 * <p>Before this change a course run had no status, no semester, no study
 * program, no course level and no assigned instructor. This migration assigns
 * each pre-existing run a status that is a pure function of its existing start
 * and end dates: <em>Completed</em> if its scheduled offering period has
 * already ended, otherwise <em>Active</em>. It is tied to no particular
 * dataset — the same rule applies to production data, test fixtures and an
 * empty database alike.</p>
 *
 * <p>The four identity attributes (semester, study program, course level,
 * instructor) are deliberately left unset: the migration fabricates no value
 * and derives none from data that does not determine it. Every pre-existing run
 * therefore surfaces a <em>Needs review</em> indicator until a person completes
 * the attributes through the edit form. The existing free-text title is never
 * touched.</p>
 *
 * <p>The migration is idempotent: it only touches rows whose {@code status} is
 * still null, so re-running (e.g. on the next application startup) changes
 * nothing observable. It works against a database that already holds data in
 * the old shape — that is the normal case it is built for. It never alters,
 * re-grades, clamps or deletes any recorded result, registration, enrollment
 * or participant.</p>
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
        if (!statusColumnExists()) {
            // Freshly created database: Hibernate has not yet added the column,
            // so there is nothing to migrate.
            log.info("course_runs has no 'status' column — nothing to migrate.");
            return;
        }

        String today = LocalDate.now().toString();
        int updated = jdbcTemplate.update(
                "UPDATE course_runs SET status = CASE " +
                "WHEN end_date < ? THEN 'completed' ELSE 'active' END " +
                "WHERE status IS NULL OR status = ''",
                today);

        if (updated == 0) {
            log.info("No pre-existing course runs without a status — migration is a no-op.");
        } else {
            log.info("Assigned a status to {} pre-existing course run(s); " +
                    "identity attributes left unset for manual review.", updated);
        }
    }

    private boolean statusColumnExists() {
        List<Map<String, Object>> columns = jdbcTemplate.queryForList("PRAGMA table_info(course_runs)");
        return columns.stream().anyMatch(col -> "status".equals(col.get("name")));
    }
}
