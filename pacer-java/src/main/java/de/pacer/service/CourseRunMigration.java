package de.pacer.service;

import de.pacer.domain.Course;
import de.pacer.domain.CourseRun;
import de.pacer.repository.CourseRepository;
import de.pacer.repository.CourseRunRepository;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.List;

/**
 * Migrates pre-existing course runs to the new schema with identity attributes and status.
 *
 * Strategy:
 * - Checks whether the "status" column exists via a metadata query. If it already exists,
 *   nothing is changed (idempotent).
 * - For runs without a status: if end_date <= today → Completed; otherwise Active.
 * - Identity attributes are left NULL so they appear as "Needs review".
 */
@Component
public class CourseRunMigration {

    private static final Logger log = LoggerFactory.getLogger(CourseRunMigration.class);
    private static final ZoneId ZONE = ZoneId.of("Europe/Berlin");

    private final CourseRunRepository courseRunRepository;
    private final CourseRepository courseRepository;

    @PersistenceContext
    private EntityManager entityManager;

    public CourseRunMigration(CourseRunRepository courseRunRepository,
                              CourseRepository courseRepository) {
        this.courseRunRepository = courseRunRepository;
        this.courseRepository = courseRepository;
    }

    /** Called by Spring after the context is ready. */
    public void migrate() {
        if (!hasStatusColumn()) {
            log.info("course_runs table has no 'status' column yet — skipping migration");
            return;
        }
        // Already migrated if all runs have a status.
        Long countWithout = countRunsWithoutStatus();
        if (countWithout == 0) {
            log.info("All course runs already have a status — nothing to migrate");
            return;
        }

        LocalDate today = LocalDate.now(ZONE);
        List<CourseRun> runs = courseRunRepository.findAll();
        for (CourseRun run : runs) {
            if (run.getStatus() == null || run.getStatus().isBlank()) {
                CourseRun enriched = entityManager.find(CourseRun.class, run.getId());
                if (enriched.getEndDate() != null && !enriched.getEndDate().isAfter(today)) {
                    enriched.setStatus("completed");
                } else {
                    enriched.setStatus("active");
                }
                courseRunRepository.save(enriched);
                log.info("Migrated course run {} (id={}) → status={} because end_date={} <= today",
                        enriched.getTitle(), enriched.getId(), enriched.getStatus(), enriched.getEndDate());
            }
        }
        log.info("Migration complete: ran for {} runs without status", countWithout);
    }

    /** Returns true if the course_runs table has a 'status' column. */
    private boolean hasStatusColumn() {
        try {
            var dbmd = entityManager.createNativeQuery(
                    "PRAGMA table_info(course_runs)").getResultList();
            for (Object row : dbmd) {
                Object[] cols = (Object[]) row;
                if ("status".equals(cols[1])) {
                    return true;
                }
            }
        } catch (Exception e) {
            // Table might not exist yet; that's OK — Hibernate will create it.
        }
        return false;
    }

    private long countRunsWithoutStatus() {
        List<Object[]> rows = entityManager.createNativeQuery(
                "SELECT COUNT(*) FROM course_runs WHERE status IS NULL OR TRIM(status) = ''")
                .getResultList();
        if (rows.isEmpty()) return 0;
        return ((Number) rows.get(0)[0]).longValue();
    }
}
