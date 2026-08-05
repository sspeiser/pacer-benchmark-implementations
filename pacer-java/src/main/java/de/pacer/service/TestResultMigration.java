package de.pacer.service;

import jakarta.persistence.Query;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

@Component
@Order(999)
public class TestResultMigration implements CommandLineRunner {

    private static final Map<Integer, Double> DIVISORS = Map.of(1, 60.0, 2, 60.0, 3, 30.0, 4, 60.0, 5, 60.0, 6, 30.0);

    @PersistenceContext
    private EntityManager em;

    private long count(String sql) {
        Query q = em.createNativeQuery(sql);
        Object r = q.getSingleResult();
        return (r instanceof Number) ? ((Number) r).longValue() : 0;
    }

    @Transactional
    public void run(String... args) {
        long total, withPct, ptsNonEmpty;
        try {
            total = count("SELECT COUNT(*) FROM test_results");
            Object pctSumObj = count("SELECT COALESCE(SUM(CASE WHEN percentage IS NOT NULL THEN 1 ELSE 0 END), 0) FROM test_results");
            withPct = (pctSumObj instanceof Number) ? ((Number) pctSumObj).longValue() : 0;
            ptsNonEmpty = count("SELECT COUNT(*) FROM test_results WHERE points IS NOT NULL");
        } catch (Exception e) {
            System.out.println("[TestResultMigration] skip—" + e.getMessage());
            return;
        }

        if (withPct == total || ptsNonEmpty == 0) {
            System.out.println("[TestResultMigration] nothing to migrate.");
            return;
        }
        System.out.printf("[TestResultMigration] migrating %d rows.\n", ptsNonEmpty);

        try {
            em.createNativeQuery("ALTER TABLE test_results ADD COLUMN percentage REAL").executeUpdate();
        } catch (Exception ignore) { }

        List<Object[]> rows = em.createNativeQuery(
                "SELECT tr.id, t.running_number, tr.points FROM test_results tr JOIN test_registrations reg ON tr.test_registration_id=reg.id JOIN tests t ON reg.test_id=t.id").getResultList();

        int done = 0, skip = 0, unk = 0, warn = 0;
        for (Object[] r : rows) {
            Long id = asLong(r[0]);
            Integer rn = asInt(r[1]);
            Object mp = r[2];
            if (mp == null) { skip++; continue; }
            Double d = DIVISORS.get(rn);
            if (d == null) { System.out.printf("[TestResultMigration] WARNING id=%d test#%d unknown%n", id, rn); unk++; continue; }
            int pts = asInt(mp);
            double pct = pts * 100.0 / d;
            em.createNativeQuery("UPDATE test_results SET percentage=:p WHERE id=:i").setParameter("p", pct).setParameter("i", id).executeUpdate();
            done++;
            if (pct < 0 || pct > 100) { System.out.printf("[TestResultMigration] WARNING id=%d test#%d pct=%.2f%n", id, rn, pct); warn++; }
        }

        em.createNativeQuery("UPDATE test_results SET percentage=NULL WHERE points IS NULL AND percentage IS NULL").executeUpdate();
        try { em.createNativeQuery("ALTER TABLE test_results DROP COLUMN points").executeUpdate(); } catch (Exception ignore) { }
        System.out.printf("[TestResultMigration] done: %d converted, %d null-skipped, %d unknown, %d oob%n", done, skip, unk, warn);
    }

    private static long asLong(Object v) { return (v instanceof Number) ? ((Number) v).longValue() : 0; }
    private static int asInt(Object v) { return (v instanceof Number) ? ((Number) v).intValue() : 0; }
}
