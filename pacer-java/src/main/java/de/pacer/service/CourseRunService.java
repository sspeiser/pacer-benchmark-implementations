package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDate;
import java.util.*;
import java.util.regex.Pattern;

/**
 * Business logic for course runs: listing (with status filter and
 * instructor scope), identity validation, create/update, and the set of
 * users a run's assigned instructor may be chosen from.
 */
@Service
public class CourseRunService {

    /** Allowed study-program values (extensible by a future change). */
    public static final List<String> STUDY_PROGRAMS = List.of("BIF", "BWI");
    /** Allowed course-level values (extensible by a future change). */
    public static final List<String> COURSE_LEVELS = List.of("PRO-1", "PRO-2");
    /** Allowed statuses. */
    public static final List<String> STATUSES = List.of("active", "completed", "demo");

    public static final String STATUS_ACTIVE = "active";
    public static final String STATUS_COMPLETED = "completed";
    public static final String STATUS_DEMO = "demo";

    /** 2026-WS / 2026-SS; anything else is rejected outside of demo runs. */
    private static final Pattern SEMESTER_FORMAT = Pattern.compile("^\\d{4}-(SS|WS)$");

    private final CourseRunRepository courseRunRepository;
    private final TestDateRepository testDateRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final UserRepository userRepository;
    private final CourseUserRepository courseUserRepository;

    public CourseRunService(CourseRunRepository courseRunRepository,
                            TestDateRepository testDateRepository,
                            CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                            UserRepository userRepository,
                            CourseUserRepository courseUserRepository) {
        this.courseRunRepository = courseRunRepository;
        this.testDateRepository = testDateRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.userRepository = userRepository;
        this.courseUserRepository = courseUserRepository;
    }

    /** A list row: the run plus the two per-run counts the table shows. */
    public record RunRow(CourseRun run, List<TestDate> testDates, long enrolled) {}

    /**
     * All runs of the course, optionally filtered by status and narrowed to
     * the viewer's own runs, sorted by semester (descending, unset last),
     * then study program (ascending), then course level (ascending).
     */
    public List<RunRow> listRuns(Course course, String statusFilter, String scope, User viewer) {
        List<CourseRun> runs = courseRunRepository.findByCourseOrderByStartDate(course);

        boolean myRuns = "my".equalsIgnoreCase(scope);
        if (myRuns) {
            runs = runs.stream()
                    .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(viewer.getId()))
                    .toList();
        }
        if (statusFilter != null && !statusFilter.isBlank() && !"all".equalsIgnoreCase(statusFilter)) {
            runs = runs.stream().filter(r -> statusFilter.equalsIgnoreCase(normalizeStatus(r.getStatus()))).toList();
        }

        runs = new ArrayList<>(runs);
        runs.sort(
                Comparator.comparing((CourseRun r) -> blankToNull(r.getSemester()),
                        Comparator.nullsLast(Comparator.reverseOrder()))
                        .thenComparing(r -> blankToNull(r.getStudyProgram()),
                                Comparator.nullsFirst(Comparator.naturalOrder()))
                        .thenComparing(r -> blankToNull(r.getCourseLevel()),
                                Comparator.nullsFirst(Comparator.naturalOrder()))
                        .thenComparing(r -> r.getTitle() == null ? "" : r.getTitle(), Comparator.naturalOrder())
        );

        List<RunRow> rows = new ArrayList<>();
        for (CourseRun run : runs) {
            List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
            long enrolled = courseRunEnrollmentRepository.countByCourseRun(run);
            rows.add(new RunRow(run, testDates, enrolled));
        }
        return rows;
    }

    /**
     * Candidates for the run's assigned instructor: every staff user of the
     * application together with every instructor of the course. A run's
     * currently assigned instructor is always included even if the sets above
     * do not contain them yet.
     */
    public List<User> instructorCandidates(Course course, User currentlyAssigned) {
        Set<Long> ids = new LinkedHashSet<>();
        if (currentlyAssigned != null) {
            ids.add(currentlyAssigned.getId());
        }
        for (User staff : userRepository.findByIsStaffTrue()) {
            ids.add(staff.getId());
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            ids.add(cu.getUser().getId());
        }
        if (ids.isEmpty()) {
            return List.of();
        }
        List<User> candidates = userRepository.findAllById(ids);
        candidates.sort(Comparator.comparing(
                (User u) -> u.getUsername() == null ? "" : u.getUsername().toLowerCase(Locale.ROOT)));
        return candidates;
    }

    /**
     * Validates the form values that must hold before a run is created or
     * updated. Returns an error message, or null when the values are
     * acceptable. The semester format rule does not apply to demo runs (and a
     * missing semester is allowed for any run — that is surfaced as "Needs
     * review" in the list instead).
     */
    public String validate(String title, String semester, String status) {
        if (title == null || title.isBlank()) {
            return "Title is required.";
        }
        String s = semester == null ? "" : semester.trim();
        if (!s.isEmpty() && !STATUS_DEMO.equalsIgnoreCase(normalizeStatus(status))
                && !SEMESTER_FORMAT.matcher(s).matches()) {
            return "Semester must look like 2026-WS or 2026-SS.";
        }
        return null;
    }

    /** The stored identity values for a new or edited run. */
    public record RunIdentity(
            String title,
            String semester,
            String studyProgram,
            String courseLevel,
            User instructor,
            String status,
            LocalDate startDate,
            LocalDate endDate,
            int weeks,
            String excludedWeeks,
            int testDateCount
    ) {}

    @Transactional
    public CourseRun create(Course course, RunIdentity identity) {
        CourseRun run = new CourseRun();
        apply(course, run, identity);
        return courseRunRepository.save(run);
    }

    @Transactional
    public void update(CourseRun run, RunIdentity identity) {
        apply(null, run, identity);
        courseRunRepository.save(run);
    }

    private void apply(Course course, CourseRun run, RunIdentity i) {
        if (course != null) {
            run.setCourse(course);
        }
        run.setTitle(i.title() == null ? "" : i.title().trim());
        run.setSemester(blankToNull(i.semester()));
        run.setStudyProgram(blankToNull(i.studyProgram()));
        run.setCourseLevel(blankToNull(i.courseLevel()));
        run.setInstructor(i.instructor());
        run.setStatus(normalizeStatus(i.status()));
        run.setStartDate(i.startDate());
        run.setEndDate(i.endDate());
        run.setWeeks(i.weeks() <= 0 ? 12 : i.weeks());
        run.setExcludedWeeks(toWeeksJson(i.excludedWeeks()));
        run.setTestDateCount(i.testDateCount() <= 0 ? 6 : i.testDateCount());
    }

    /** "active"/"Active"/""  ->  "active" (lowercase stored value). */
    public static String normalizeStatus(String status) {
        if (status == null || status.isBlank()) {
            return STATUS_ACTIVE;
        }
        String s = status.trim().toLowerCase(Locale.ROOT);
        return STATUSES.contains(s) ? s : STATUS_ACTIVE;
    }

    public static String statusLabel(String status) {
        String s = normalizeStatus(status);
        return s.substring(0, 1).toUpperCase(Locale.ROOT) + s.substring(1);
    }

    static String blankToNull(String s) {
        if (s == null) {
            return null;
        }
        s = s.trim();
        return s.isEmpty() ? null : s;
    }

    /** "2, 5" -> "[2,5]"; keeps the JSON list shape the rest of the app uses. */
    static String toWeeksJson(String input) {
        List<Integer> weeks = new ArrayList<>();
        if (input != null) {
            for (String part : input.split("[,\\s]+")) {
                String t = part.trim();
                if (t.isEmpty()) {
                    continue;
                }
                try {
                    weeks.add(Integer.parseInt(t));
                } catch (NumberFormatException ignored) {
                }
            }
        }
        if (weeks.isEmpty()) {
            return "[]";
        }
        return weeks.toString();
    }
}
