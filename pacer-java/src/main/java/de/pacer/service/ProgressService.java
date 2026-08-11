package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;

import java.time.*;
import java.time.temporal.ChronoUnit;
import java.time.temporal.TemporalAdjusters;
import java.util.*;
import java.util.stream.Collectors;

@Service
public class ProgressService {

    public static final ZoneId BERLIN = ZoneId.of("Europe/Berlin");

    private final ObjectMapper objectMapper;
    private final UnitRepository unitRepository;
    private final UnitProgressRepository unitProgressRepository;
    private final LearningGoalRepository learningGoalRepository;
    private final LearningGoalProgressRepository learningGoalProgressRepository;
    private final TestRepository testRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;

    public ProgressService(ObjectMapper objectMapper,
                           UnitRepository unitRepository,
                           UnitProgressRepository unitProgressRepository,
                           LearningGoalRepository learningGoalRepository,
                           LearningGoalProgressRepository learningGoalProgressRepository,
                           TestRepository testRepository,
                           TestRegistrationRepository testRegistrationRepository,
                           TestResultRepository testResultRepository,
                           CourseRunRepository courseRunRepository,
                           CourseRunEnrollmentRepository courseRunEnrollmentRepository) {
        this.objectMapper = objectMapper;
        this.unitRepository = unitRepository;
        this.unitProgressRepository = unitProgressRepository;
        this.learningGoalRepository = learningGoalRepository;
        this.learningGoalProgressRepository = learningGoalProgressRepository;
        this.testRepository = testRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
    }

    // =========================================================================
    // Schedule building
    // =========================================================================

    /**
     * Returns a map of unit ID -> due datetime, based on the user's pace and their
     * actually-enrolled course runs (in enrollment order). If the user hasn't enrolled
     * in as many runs as their pace requires yet, "phantom weeks" (sized after the
     * first enrolled run) extend the projected schedule so due weeks beyond the real
     * runs are left undated rather than snapping to the last known week.
     */
    public Map<Long, LocalDateTime> buildUnitSchedule(Course course, String pace, User user) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        if (units.isEmpty()) return Map.of();

        List<CourseRun> enrolledRuns = loadEnrolledRuns(user, course);
        int numRequired = paceCourseRunCount(course, pace);
        if (enrolledRuns.size() > numRequired) {
            enrolledRuns = enrolledRuns.subList(0, numRequired);
        }
        if (enrolledRuns.isEmpty()) return Map.of();

        Map<Integer, LocalDate> weekToDate = buildWeekToDateMap(enrolledRuns);
        int realWeeks = weekToDate.size();
        int phantomWeeks = 0;
        if (enrolledRuns.size() < numRequired) {
            int missingRuns = numRequired - enrolledRuns.size();
            CourseRun first = enrolledRuns.get(0);
            int effectiveWeeksOfFirstRun = first.getWeeks() - parseExcludedWeeks(first.getExcludedWeeks()).size();
            phantomWeeks = missingRuns * effectiveWeeksOfFirstRun;
        }
        int projectedTotalWeeks = realWeeks + phantomWeeks;
        if (projectedTotalWeeks == 0) return Map.of();

        int N = units.size();
        Map<Long, LocalDateTime> schedule = new LinkedHashMap<>();
        for (int i = 0; i < N; i++) {
            int dueWeek = computeDueWeek(i, N, projectedTotalWeeks, pace);
            LocalDate weekEnd = weekToDate.get(dueWeek);
            if (weekEnd != null) {
                schedule.put(units.get(i).getId(), weekEnd.atTime(23, 59, 59).atZone(BERLIN).toLocalDateTime());
            }
        }
        return schedule;
    }

    /**
     * Returns a map of test ID -> due datetime.
     * Tests are placed after their afterUnit's due date (or the last real week if no afterUnit).
     */
    public Map<Long, LocalDateTime> buildTestSchedule(Course course, String pace, User user) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        if (tests.isEmpty()) return Map.of();

        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);

        List<CourseRun> enrolledRuns = loadEnrolledRuns(user, course);
        int numRequired = paceCourseRunCount(course, pace);
        if (enrolledRuns.size() > numRequired) {
            enrolledRuns = enrolledRuns.subList(0, numRequired);
        }
        Map<Integer, LocalDate> weekToDate = buildWeekToDateMap(enrolledRuns);
        LocalDateTime lastDate = weekToDate.isEmpty()
                ? LocalDateTime.now()
                : weekToDate.get(weekToDate.size()).atTime(23, 59, 59).atZone(BERLIN).toLocalDateTime();

        Map<Long, LocalDateTime> schedule = new LinkedHashMap<>();
        for (Test test : tests) {
            LocalDateTime due;
            if (test.getAfterUnit() != null) {
                due = unitSchedule.getOrDefault(test.getAfterUnit().getId(), lastDate);
            } else {
                due = lastDate;
            }
            schedule.put(test.getId(), due);
        }
        return schedule;
    }

    private List<CourseRun> loadEnrolledRuns(User user, Course course) {
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        return enrollments.stream()
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .map(CourseRunEnrollment::getCourseRun)
                .toList();
    }

    // Sprint/normal: floor(i * T / N) + 1. Marathon: ceil((i+1) * T / N). See AGENTS.md
    // "Domain: Scheduling Algorithm". Both forms are 1-indexed, matching buildWeekToDateMap.
    private int computeDueWeek(int i, int N, int T, String pace) {
        return "marathon".equals(pace)
                ? (int) Math.ceil((double) (i + 1) * T / N)
                : (int) Math.floor((double) i * T / N) + 1;
    }

    private int paceCourseRunCount(Course course, String pace) {
        return switch (pace) {
            case "sprint" -> course.getSprintCourseRuns();
            case "marathon" -> course.getMarathonCourseRuns();
            default -> course.getNormalCourseRuns();
        };
    }

    // Maps 1-indexed overall week number -> the Sunday date of that week, across runs
    // in the given order (skipping excluded weeks).
    private Map<Integer, LocalDate> buildWeekToDateMap(List<CourseRun> runs) {
        Map<Integer, LocalDate> weekToDate = new LinkedHashMap<>();
        int overallWeek = 0;
        for (CourseRun run : runs) {
            Set<Integer> excluded = parseExcludedWeeks(run.getExcludedWeeks());
            LocalDate firstSunday = run.getStartDate().with(TemporalAdjusters.nextOrSame(DayOfWeek.SUNDAY));
            for (int weekNum = 1; weekNum <= run.getWeeks(); weekNum++) {
                if (excluded.contains(weekNum)) continue;
                overallWeek++;
                weekToDate.put(overallWeek, firstSunday.plusWeeks(weekNum - 1));
            }
        }
        return weekToDate;
    }

    private Set<Integer> parseExcludedWeeks(String json) {
        if (json == null || json.isBlank() || json.equals("[]")) return Set.of();
        try {
            List<Integer> list = objectMapper.readValue(json, new TypeReference<>() {});
            return new HashSet<>(list);
        } catch (Exception e) {
            return Set.of();
        }
    }

    // =========================================================================
    // Status calculation
    // =========================================================================

    public enum UnitStatus {
        NOT_STARTED, IN_PROGRESS, BEHIND, COMPLETED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_STARTED -> "grey";
                case IN_PROGRESS -> "blue";
                case BEHIND -> "yellow";
                case COMPLETED -> "green";
                case OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_STARTED -> "Not yet due";
                case IN_PROGRESS -> "In progress";
                case BEHIND -> "Behind";
                case COMPLETED -> "Completed";
                case OVERDUE -> "Overdue";
            };
        }
    }

    public enum TestStatus {
        NOT_REGISTERED, REGISTERED, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_REGISTERED -> "grey";
                case REGISTERED -> "pending";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case REGISTERED -> "Registered";
                case PASSED -> "Passed";
                case FAILED -> "Failed";
                case OVERDUE -> "Overdue";
            };
        }
    }

    // Due date passed, started but not finished -> BEHIND (yellow); due date passed,
    // never started -> OVERDUE (red); see AGENTS.md "Domain: Unit States".
    public UnitStatus calculateUnitStatus(UnitProgress progress, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        if (progress == null || progress.getStartedAt() == null) {
            return overdue ? UnitStatus.OVERDUE : UnitStatus.NOT_STARTED;
        }
        if (progress.getFinishedAt() != null) return UnitStatus.COMPLETED;
        return overdue ? UnitStatus.BEHIND : UnitStatus.IN_PROGRESS;
    }

    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        // A recorded absence means the test was not taken: it behaves like a test
        // the student never registered for (attendance is authoritative, even over
        // a stray pass/fail value).
        if (registration == null || (result != null && !result.isAttended())) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (isPassedResult(result)) return TestStatus.PASSED;
        if (isFailedResult(result)) return TestStatus.FAILED;
        // Registered or attended but no pass/fail recorded yet (a score alone is
        // not a grade): awaiting a grade, never failed and never overdue.
        return TestStatus.REGISTERED;
    }

    /** Passed means attended with a passing result recorded. */
    public static boolean isPassedResult(TestResult result) {
        return result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed());
    }

    /** Failed means attended with a failing result recorded — in no other case. */
    public static boolean isFailedResult(TestResult result) {
        return result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed());
    }

    // =========================================================================
    // Cross-run test aggregation
    // =========================================================================

    public record TestOutcome(TestRegistration registration, TestResult result) {}

    /**
     * Best (registration, result) per test id, aggregated across every run the
     * user has ever registered in: a pass in any run beats a fail, which beats
     * a pending registration. This is what makes progress read the same on
     * every run's overview and survive moves between runs.
     */
    public Map<Long, TestOutcome> aggregateTestOutcomes(User user, Long courseId) {
        Map<Long, TestOutcome> byTestId = new HashMap<>();
        for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(user, courseId)) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            TestOutcome existing = byTestId.get(tr.getTest().getId());
            if (existing == null || outcomeRank(result) > outcomeRank(existing.result())) {
                byTestId.put(tr.getTest().getId(), new TestOutcome(tr, result));
            }
        }
        return byTestId;
    }

    private static int outcomeRank(TestResult result) {
        if (isPassedResult(result)) return 4;
        if (isFailedResult(result)) return 3;
        if (result == null) return 1;
        // Attended but ungraded outranks a bare registration; a recorded absence
        // ranks lowest — the test was not taken.
        return result.isAttended() ? 2 : 0;
    }

    // =========================================================================
    // Instructor overview
    // =========================================================================

    // On track (default) / Behind (2+ units overdue OR 1+ test overdue) / At risk
    // (4+ units overdue OR 2+ tests overdue) — see AGENTS.md "Participant Overview Status".
    public enum ParticipantStatus {
        GREEN, YELLOW, RED;

        public String cssClass() {
            return name().toLowerCase();
        }

        public String label() {
            return switch (this) {
                case GREEN -> "On track";
                case YELLOW -> "Behind";
                case RED -> "At risk";
            };
        }
    }

    public record ParticipantOverviewRow(
            User user,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            ParticipantStatus status
    ) {}

    public List<ParticipantOverviewRow> getInstructorOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        // Precompute goal counts per unit
        int totalGoals = 0;
        Map<Long, Integer> goalCountByUnit = new HashMap<>();
        for (Unit unit : units) {
            int count = learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
            goalCountByUnit.put(unit.getId(), count);
            totalGoals += count;
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            String pace = cu.getPace();
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            List<LearningGoalProgress> goalProgresses = learningGoalProgressRepository.findByUserAndCourseId(user, course.getId());
            int goalsAchieved = goalProgresses.size();

            Map<Long, TestOutcome> outcomes = aggregateTestOutcomes(user, course.getId());
            int registered = outcomes.size();
            int passed = 0;
            for (TestOutcome outcome : outcomes.values()) {
                if (isPassedResult(outcome.result())) passed++;
            }

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                TestOutcome outcome = outcomes.get(test.getId());
                TestStatus status = calculateTestStatus(
                        outcome == null ? null : outcome.registration(),
                        outcome == null ? null : outcome.result(),
                        testSchedule.get(test.getId()), now);
                if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, overall));
        }
        return rows;
    }

    // =========================================================================
    // Course-run overview
    // =========================================================================

    public record RunParticipantRow(
            User user,
            String pace,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            int totalTests,
            int testsFailed,
            Integer openFailures,
            Long daysSinceLastAttended,
            boolean registeredAhead,
            Long nextTestId,
            ParticipantStatus status
    ) {}

    /** Per-test next-test distribution over one run's participants. */
    public record NextTestSummaryRow(Test test, int upNext, int secondOrLaterTry) {}

    /**
     * Per-participant figures for one course run's roster: the same numbers the
     * course-wide overview uses, computed for the given users only. Pace falls
     * back to "normal" for users without a CourseUser record.
     */
    public List<RunParticipantRow> getRunOverview(Course course, List<User> users, Map<Long, String> paceByUserId) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        LocalDateTime now = LocalDateTime.now();

        List<RunParticipantRow> rows = new ArrayList<>();
        for (User user : users) {
            String pace = paceByUserId.getOrDefault(user.getId(), "normal");
            if (pace == null || pace.isBlank()) pace = "normal";

            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getFinishedAt() != null) completed++;
            }

            Map<Long, TestOutcome> outcomes = aggregateTestOutcomes(user, course.getId());
            int passed = 0;
            for (TestOutcome outcome : outcomes.values()) {
                if (isPassedResult(outcome.result())) passed++;
            }

            // Every sitting across the whole course history: total failed
            // sittings, failed sittings per test, last attended test date and
            // whether any registration lies ahead.
            int totalFailedSittings = 0;
            Map<Long, Integer> failedSittingsByTestId = new HashMap<>();
            LocalDateTime lastAttendedAt = null;
            boolean registeredAhead = false;
            for (TestRegistration tr : testRegistrationRepository.findByUserAndCourseId(user, course.getId())) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (isFailedResult(result)) {
                    totalFailedSittings++;
                    failedSittingsByTestId.merge(tr.getTest().getId(), 1, Integer::sum);
                }
                LocalDateTime scheduledAt = tr.getTestDate().getScheduledAt();
                if (result != null && result.isAttended() && scheduledAt != null
                        && (lastAttendedAt == null || scheduledAt.isAfter(lastAttendedAt))) {
                    lastAttendedAt = scheduledAt;
                }
                if (scheduledAt != null && scheduledAt.isAfter(now)) {
                    registeredAhead = true;
                }
            }

            Long nextTestId = null;
            for (Test test : tests) {
                TestOutcome outcome = outcomes.get(test.getId());
                if (!isPassedResult(outcome == null ? null : outcome.result())) {
                    nextTestId = test.getId();
                    break;
                }
            }
            Integer openFailures = nextTestId == null ? null
                    : failedSittingsByTestId.getOrDefault(nextTestId, 0);
            Long daysSinceLastAttended = lastAttendedAt == null ? null
                    : ChronoUnit.DAYS.between(lastAttendedAt.toLocalDate(), now.toLocalDate());

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                TestOutcome outcome = outcomes.get(test.getId());
                TestStatus status = calculateTestStatus(
                        outcome == null ? null : outcome.registration(),
                        outcome == null ? null : outcome.result(),
                        testSchedule.get(test.getId()), now);
                if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            rows.add(new RunParticipantRow(user, pace, completed, units.size(), passed, tests.size(),
                    totalFailedSittings, openFailures, daysSinceLastAttended, registeredAhead,
                    nextTestId, overall));
        }
        return rows;
    }

    /**
     * For each test of the course in order: how many of the given participants
     * have it as their next test, and how many of those have failed it before.
     */
    public List<NextTestSummaryRow> buildNextTestSummary(Course course, List<RunParticipantRow> rows) {
        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test test : testRepository.findByCourseOrderByRunningNumber(course)) {
            int upNext = 0, secondOrLaterTry = 0;
            for (RunParticipantRow row : rows) {
                if (test.getId().equals(row.nextTestId())) {
                    upNext++;
                    if (row.openFailures() != null && row.openFailures() > 0) secondOrLaterTry++;
                }
            }
            summary.add(new NextTestSummaryRow(test, upNext, secondOrLaterTry));
        }
        return summary;
    }
}
