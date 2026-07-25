package de.pacer.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.time.LocalDate;
import java.time.ZoneId;

// One-time migration for pre-existing course runs (spec 002): course_runs.status did not exist
// before, so Hibernate's ddl-auto=update adds it as NULL on every existing row. This backfills
// those rows with "completed" (if the run's end date has already passed) or "active" (otherwise),
// and leaves the identity attributes (semester, study_program, course_level, instructor_id)
// untouched/unset — they are filled in later through the edit form, never fabricated here.
// Only touches rows where status is still NULL, so it is idempotent and safe to run on every
// startup, against old-shape data, fixture data or an empty database alike.
@Component
public class CourseRunIdentityMigration implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(CourseRunIdentityMigration.class);

    private final DataSource dataSource;

    public CourseRunIdentityMigration(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    @Override
    public void run(ApplicationArguments args) throws Exception {
        try (Connection conn = dataSource.getConnection()) {
            if (!hasColumn(conn, "course_runs", "status") || !hasColumn(conn, "course_runs", "end_date")) {
                return;
            }
            migrate(conn);
        }
    }

    private boolean hasColumn(Connection conn, String table, String column) throws SQLException {
        try (Statement st = conn.createStatement();
             ResultSet rs = st.executeQuery("PRAGMA table_info(" + table + ")")) {
            while (rs.next()) {
                if (rs.getString("name").equalsIgnoreCase(column)) {
                    return true;
                }
            }
        }
        return false;
    }

    private void migrate(Connection conn) throws SQLException {
        // end_date is stored as a bare "YYYY-MM-DD" TEXT column, so lexicographic comparison
        // against a same-format string is chronological comparison.
        String today = LocalDate.now(ZoneId.of("Europe/Berlin")).toString();
        String updateSql =
                "UPDATE course_runs SET status = CASE WHEN end_date < ? THEN 'completed' ELSE 'active' END " +
                "WHERE status IS NULL";
        try (PreparedStatement update = conn.prepareStatement(updateSql)) {
            update.setString(1, today);
            int updated = update.executeUpdate();
            if (updated > 0) {
                log.info("Backfilled status on {} pre-existing course run(s); identity attributes left unset.", updated);
            }
        }
    }
}
