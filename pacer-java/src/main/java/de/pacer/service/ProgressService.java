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

/** Aggregated test results for a user across all runs. */
record AggregatedTestResults(
        Map<Long, TestRegistration> bestRegistrationByTestId,
        int testsRegistered,
        int testsPassed,
        int testsFailed
) {}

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
    private final UserRepository userRepository;
    private final TestDateRepository testDateRepository;

    public ProgressService(ObjectMapper objectMapper,
                           UnitRepository unitRepository,
                           UnitProgressRepository unitProgressRepository,
                           LearningGoalRepository learningGoalRepository,
                           LearningGoalProgressRepository learningGoalProgressRepository,
                           TestRepository testRepository,
                           TestRegistrationRepository testRegistrationRepository,
                           TestResultRepository testResultRepository,
                           CourseRunRepository courseRunRepository,
                           CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                           UserRepository userRepository,
                           TestDateRepository testDateRepository) {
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
        this.userRepository = userRepository;
        this.testDateRepository = testDateRepository;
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
        NOT_REGISTERED, REGISTERED, PENDING_GRADE, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_REGISTERED -> "grey";
                case REGISTERED -> "pending";
                case PENDING_GRADE -> "pending";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case REGISTERED -> "Registered";
                case PENDING_GRADE -> "Pending grade";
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
        if (registration == null) {
            // Never registered — unchanged: overdue after date passes, not yet due before
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (result != null) {
            // Attendance is authoritative: an absent student never failed or passed
            if (!result.isAttended()) {
                boolean overdue = dueDate != null && now.isAfter(dueDate);
                return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
            }
            // Attended — check pass/fail result
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
            // Attended but no pass/fail decision recorded → awaiting grade
            return TestStatus.PENDING_GRADE;
        }
        // Registered but no result at all
        return TestStatus.REGISTERED;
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
            int testsFailed,
            String nextUnit,
            String nextTest,
            ParticipantStatus status,
            int courseRunsCount
    ) {}

    /** Per-participant metrics for the run overview page. */
    public record RunOverviewRow(
            User user,
            int courseRunsCount,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            int testsRegistered,
            ParticipantStatus status,
            int totalFailures,
            String openFailures,
            String daysSinceLastAttended,
            boolean hasFutureRegistration
    ) {}

    /** One row in the next-test summary table. */
    public record NextTestSummaryRow(
            int testNumber,
            String testTitle,
            int upNext,
            int retryCount
    ) {}

    /**
     * Aggregate test results for a user across all runs they have ever been enrolled in.
     * For each test (by test ID), picks the best result: pass > fail > no result.
     */
    private AggregatedTestResults aggregateTestResults(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, TestRegistration> bestRegByTestId = new LinkedHashMap<>();
        int passed = 0, failed = 0;

        for (Test test : tests) {
            List<TestRegistration> regs = testRegistrationRepository.findByUserIdAndTestId(user.getId(), test.getId());
            TestRegistration best = null;
            boolean hasPass = false;
            boolean hasFail = false;
            for (TestRegistration reg : regs) {
                Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
                if (result.isPresent()) {
                    TestResult r = result.get();
                    // Only attended results count toward pass/fail
                    if (r.isAttended()) {
                        if (Boolean.TRUE.equals(r.getPassed())) {
                            hasPass = true;
                            best = reg; // prefer attended pass
                        } else if (!hasPass && Boolean.FALSE.equals(r.getPassed())) {
                            hasFail = true;
                            if (best == null) best = reg;
                        }
                    }
                    // Absent results: don't affect pass/fail counts, but can still be "best" fallback
                    else if (best == null) {
                        best = reg;
                    }
                } else if (best == null) {
                    best = reg; // fallback to registration without result
                }
            }
            if (hasPass) passed++;
            else if (hasFail) failed++;
            if (best != null) bestRegByTestId.put(test.getId(), best);
        }

        return new AggregatedTestResults(bestRegByTestId, bestRegByTestId.size(), passed, failed);
    }

    /** Count of distinct non-demo course runs a user is enrolled in for this course. */
    private int countNonDemoRuns(User user, Course course) {
        Set<Long> runIds = new HashSet<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseIdExcludingDemo(user, course.getId())) {
            runIds.add(e.getCourseRun().getId());
        }
        return runIds.size();
    }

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

            // Filter out staff users
            if (user.isStaff()) continue;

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

            // Cross-run test result aggregation
            AggregatedTestResults agg = aggregateTestResults(user, course);
            Map<Long, TestRegistration> registrationByTestId = agg.bestRegistrationByTestId();

            // Next unit: the first (by running number) not yet completed; "—" if all done.
            String nextUnit = "—";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // Next test: the first (by running number) not yet passed; "—" if all passed.
            String nextTest = "—";
            for (Test test : tests) {
                boolean passedThis = registrationByTestId.containsKey(test.getId())
                        && testResultRepository.findByTestRegistration(registrationByTestId.get(test.getId()))
                                .map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false);
                if (!passedThis) {
                    nextTest = test.getTitle();
                    break;
                }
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
                TestRegistration reg = registrationByTestId.get(test.getId());
                TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
                TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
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

            // Count non-demo runs this user is enrolled in
            int courseRunsCount = countNonDemoRuns(user, course);

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, agg.testsRegistered(), agg.testsPassed(), agg.testsFailed(), nextUnit, nextTest, overall, courseRunsCount));
        }
        return rows;
    }

    // =========================================================================
    // Run overview (per-run participant metrics + next-test summary)
    // =========================================================================

    /**
     * Count all failed sittings for a user across all tests and all runs.
     * A "failed sitting" is an attended test result graded as failing.
     */
    private int countTotalFailedSittings(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int total = 0;
        for (Test test : tests) {
            for (TestRegistration reg : testRegistrationRepository.findByUserIdAndTestId(user.getId(), test.getId())) {
                Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
                if (result.isPresent() && result.get().isAttended() && Boolean.FALSE.equals(result.get().getPassed())) {
                    total++;
                }
            }
        }
        return total;
    }

    /**
     * Find the user's next test: the lowest-numbered test with no passing attended result.
     * Returns null if the user has passed every test.
     */
    private Test findNextTest(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test test : tests) {
            boolean hasPassingResult = false;
            for (TestRegistration reg : testRegistrationRepository.findByUserIdAndTestId(user.getId(), test.getId())) {
                Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
                if (result.isPresent() && result.get().isAttended() && Boolean.TRUE.equals(result.get().getPassed())) {
                    hasPassingResult = true;
                    break;
                }
            }
            if (!hasPassingResult) return test;
        }
        return null;
    }

    /**
     * Count failed sittings of a specific test for a user.
     */
    private int countFailedSittingsOfTest(User user, Test test) {
        int count = 0;
        for (TestRegistration reg : testRegistrationRepository.findByUserIdAndTestId(user.getId(), test.getId())) {
            Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
            if (result.isPresent() && result.get().isAttended() && Boolean.FALSE.equals(result.get().getPassed())) {
                count++;
            }
        }
        return count;
    }

    /**
     * Find the LocalDateTime of the most recent attended test for a user.
     */
    private Optional<LocalDateTime> findLastAttendedTestDate(User user, Course course) {
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
        LocalDateTime latest = null;
        for (TestRegistration reg : regs) {
            Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
            if (result.isPresent() && result.get().isAttended()) {
                LocalDateTime scheduledAt = reg.getTestDate().getScheduledAt();
                if (scheduledAt != null && (latest == null || scheduledAt.isAfter(latest))) {
                    latest = scheduledAt;
                }
            }
        }
        return Optional.ofNullable(latest);
    }

    /**
     * Check whether the user has any test registration for a future date.
     */
    private boolean hasFutureRegistration(User user, Course course) {
        LocalDateTime now = LocalDateTime.now();
        List<TestRegistration> regs = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
        for (TestRegistration reg : regs) {
            if (reg.getTestDate().getScheduledAt().isAfter(now)) {
                return true;
            }
        }
        return false;
    }

    /**
     * Compute per-participant rows for the run overview page.
     */
    public List<RunOverviewRow> getRunOverviewRows(Course course, List<CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        List<RunOverviewRow> rows = new ArrayList<>();
        for (CourseUser cu : participants) {
            User user = cu.getUser();
            String pace = cu.getPace();

            // Unit progress
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            int completed = 0;
            for (UnitProgress up : unitProgresses) {
                if (up.getFinishedAt() != null) completed++;
            }

            // Cross-run test aggregation (reuse existing method for passed/registered counts)
            AggregatedTestResults agg = aggregateTestResults(user, course);

            // Overdue calculations (for status)
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitProgress up = null;
                for (UnitProgress up2 : unitProgresses) {
                    if (up2.getUnit().getId().equals(unit.getId())) { up = up2; break; }
                }
                UnitStatus status = calculateUnitStatus(up, unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (de.pacer.domain.Test test : testRepository.findByCourseOrderByRunningNumber(course)) {
                TestRegistration reg = agg.bestRegistrationByTestId().get(test.getId());
                TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
                TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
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

            // New metrics
            int totalFailures = countTotalFailedSittings(user, course);

            Test nextTest = findNextTest(user, course);
            String openFailures;
            if (nextTest == null) {
                openFailures = "—";
            } else {
                openFailures = String.valueOf(countFailedSittingsOfTest(user, nextTest));
            }

            String daysSinceLastAttended;
            Optional<LocalDateTime> lastAttended = findLastAttendedTestDate(user, course);
            if (lastAttended.isPresent()) {
                long days = ChronoUnit.DAYS.between(lastAttended.get().toLocalDate(), now.toLocalDate());
                daysSinceLastAttended = String.valueOf(days);
            } else {
                daysSinceLastAttended = "—";
            }

            boolean registeredAhead = hasFutureRegistration(user, course);

            int courseRunsCount = countNonDemoRuns(user, course);

            rows.add(new RunOverviewRow(user, courseRunsCount, completed, totalUnits,
                    agg.testsPassed(), agg.testsRegistered(), overall,
                    totalFailures, openFailures, daysSinceLastAttended, registeredAhead));
        }
        return rows;
    }

    /**
     * Compute the next-test summary for a run's participants.
     */
    public List<NextTestSummaryRow> getNextTestSummary(Course course, List<CourseUser> participants) {
        List<de.pacer.domain.Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // For each participant, determine next test and whether they have prior failures.
        record ParticipantNextTest(de.pacer.domain.Test nextTest, int totalFailures) {}
        List<ParticipantNextTest> participantNextTests = new ArrayList<>();
        for (CourseUser cu : participants) {
            User user = cu.getUser();
            Test nextTest = findNextTest(user, course);
            if (nextTest != null) {
                int failures = countTotalFailedSittingsOfTest(user, nextTest);
                participantNextTests.add(new ParticipantNextTest(nextTest, failures));
            }
            // Participants with no next test (all passed) don't contribute to any test's up-next count.
        }

        List<NextTestSummaryRow> rows = new ArrayList<>();
        for (de.pacer.domain.Test test : tests) {
            int upNext = 0;
            int retryCount = 0;
            for (ParticipantNextTest pnt : participantNextTests) {
                if (pnt.nextTest.getId().equals(test.getId())) {
                    upNext++;
                    if (pnt.totalFailures > 0) {
                        retryCount++;
                    }
                }
            }
            rows.add(new NextTestSummaryRow(test.getRunningNumber(), test.getTitle(), upNext, retryCount));
        }
        return rows;
    }

    /** Count failed sittings of a specific test for a user (package-private variant). */
    private int countTotalFailedSittingsOfTest(User user, de.pacer.domain.Test test) {
        return countFailedSittingsOfTest(user, test);
    }
}
