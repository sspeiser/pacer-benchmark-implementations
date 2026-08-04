package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;

import java.time.*;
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
        if (registration == null) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (result != null) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        }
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
            ParticipantStatus status
    ) {}

    /** Run-scoped participant overview row — shows next unit, next test, failed count, and cross-run course run count. */
    public record RunParticipantOverviewRow(
            User user,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsCompleted,
            int testsFailed,
            String nextUnit,
            String nextTest,
            ParticipantStatus status,
            int courseRuns
    ) {}

    /** Returns run-scoped overview rows for the participants enrolled in the given course run. */
    public List<RunParticipantOverviewRow> getRunOverview(de.pacer.domain.Course course,
                                                           de.pacer.domain.CourseRun run,
                                                           List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now(BERLIN);

        // Collect the test dates belonging to this run so we know which registrations belong here
        Set<Long> testDateIdsInRun = testDateRepository.findByCourseRunOrderByScheduledAt(run)
                .stream().map(TestDate::getId).collect(java.util.stream.Collectors.toSet());

        // Cross-run aggregation: all registrations for each user across ALL runs
        Map<Long, List<TestRegistration>> registrationsByTestId = new HashMap<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            List<TestRegistration> allRegs = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            for (TestRegistration tr : allRegs) {
                registrationsByTestId.computeIfAbsent(tr.getTest().getId(), k -> new ArrayList<>()).add(tr);
            }
        }

        // Pre-compute cross-run best results per test
        Map<Long, AggregatedTestResult> crossRunResults = new HashMap<>();
        for (Map.Entry<Long, List<TestRegistration>> entry : registrationsByTestId.entrySet()) {
            Long testId = entry.getKey();
            List<TestRegistration> regs = entry.getValue();
            boolean anyPassed = false;
            boolean hasAnyResult = false;
            boolean allFailed = true;
            for (TestRegistration tr : regs) {
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    hasAnyResult = true;
                    if (Boolean.TRUE.equals(result.get().getPassed())) {
                        anyPassed = true;
                        allFailed = false;
                    } else if (Boolean.FALSE.equals(result.get().getPassed())) {
                        // failed, but not the final word until we check all
                    } else {
                        // passed is null — has result but no pass/fail set
                        allFailed = false;
                    }
                }
            }
            crossRunResults.put(testId, new AggregatedTestResult(hasAnyResult, anyPassed, hasAnyResult && allFailed));
        }

        List<RunParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            String pace = cu.getPace();

            // --- Unit progress (global across runs) ---
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            // Next unit: first unit that is not yet finished
            String nextUnit = "—";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // --- Test registrations scoped to this run's test dates ---
            List<TestRegistration> allRegistrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            List<TestRegistration> runRegistrations = new ArrayList<>();
            for (TestRegistration tr : allRegistrations) {
                if (testDateIdsInRun.contains(tr.getTestDate().getId())) {
                    runRegistrations.add(tr);
                }
            }

            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            int registered = 0;
            for (TestRegistration tr : runRegistrations) {
                registrationByTestId.put(tr.getTest().getId(), tr);
                registered++;
            }

            // --- Cross-run test aggregation for completed/failed counts ---
            int testCompleted = 0;
            int testFailed = 0;
            for (Test test : tests) {
                AggregatedTestResult agg = crossRunResults.get(test.getId());
                if (agg != null) {
                    if (agg.hasAnyResult) testCompleted++;
                    if (agg.isFailed) testFailed++;
                }
            }

            // Next test: first course test that has a test date in this run but the user hasn't completed yet
            String nextTest = "—";
            for (Test test : tests) {
                TestRegistration reg = registrationByTestId.get(test.getId());
                if (reg == null) {
                    // Check if this test has a test date in this run at all
                    boolean testHasDateInRun = hasTestDateForTestInRun(test, run, allRegistrations);
                    if (testHasDateInRun) {
                        nextTest = test.getTitle();
                        break;
                    }
                } else {
                    Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
                    if (result.isEmpty()) {
                        nextTest = test.getTitle();
                        break;
                    }
                }
            }

            // --- Cross-run aggregation for status computation ---
            // Build registrationByTestId from ALL registrations (cross-run) for status calc
            Map<Long, TestRegistration> allRegByTestId = new HashMap<>();
            for (TestRegistration tr : allRegistrations) {
                allRegByTestId.merge(tr.getTest().getId(), tr, (existing, replacement) -> {
                    // Keep the one with a result if available, prefer passed over failed
                    Optional<TestResult> existingResult = testResultRepository.findByTestRegistration(existing);
                    Optional<TestResult> newResult = testResultRepository.findByTestRegistration(replacement);
                    if (existingResult.isEmpty() && newResult.isPresent()) return replacement;
                    if (newResult.isEmpty()) return existing;
                    if (Boolean.TRUE.equals(newResult.get().getPassed())) return replacement;
                    if (Boolean.TRUE.equals(existingResult.get().getPassed())) return existing;
                    return existing; // both failed or neither has pass info
                });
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
                AggregatedTestResult agg = crossRunResults.get(test.getId());
                TestStatus status;
                if (agg != null && agg.hasAnyResult) {
                    // Use aggregated result for status
                    if (agg.isFailed) {
                        status = TestStatus.FAILED;
                    } else if (agg.anyPassed) {
                        status = TestStatus.PASSED;
                    } else {
                        status = TestStatus.REGISTERED; // has result but no pass/fail
                    }
                } else {
                    TestRegistration reg = allRegByTestId.get(test.getId());
                    TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
                    status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
                }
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

            // --- Course runs count (non-demo) ---
            long courseRunsCount = courseRunEnrollmentRepository.countNonDemoRunsByUser(user);

            rows.add(new RunParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    registered, testCompleted, testFailed, nextUnit, nextTest, overall,
                    (int) courseRunsCount));
        }
        return rows;
    }

    /** Helper record for aggregated cross-run test results. */
    private static class AggregatedTestResult {
        final boolean hasAnyResult;
        final boolean anyPassed;
        final boolean isFailed; // has result and ALL results are failed (no pass)

        AggregatedTestResult(boolean hasAnyResult, boolean anyPassed, boolean isFailed) {
            this.hasAnyResult = hasAnyResult;
            this.anyPassed = anyPassed;
            this.isFailed = isFailed;
        }
    }

    /** Check if a test has any registration (by anyone) on a test date in the given run. */
    private boolean hasTestDateForTestInRun(Test test, de.pacer.domain.CourseRun run, List<TestRegistration> allRegistrations) {
        Set<Long> testDateIdsInRun = testDateRepository.findByCourseRunOrderByScheduledAt(run)
                .stream().map(TestDate::getId).collect(java.util.stream.Collectors.toSet());
        for (TestRegistration tr : allRegistrations) {
            if (tr.getTest().getId().equals(test.getId()) && testDateIdsInRun.contains(tr.getTestDate().getId())) {
                return true;
            }
        }
        // If nobody registered, check via the count of registrations per test date
        // A simple heuristic: test dates exist for the run and the test exists — consider it applicable
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        if (!testDates.isEmpty()) {
            // Tests map to test dates by ordinal position; we can't determine which test date maps
            // to which test without more info. For the "next test" logic, if there are test dates
            // in this run and the user hasn't registered for a test yet, that test is potentially next.
            return true;
        }
        return false;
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

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            int registered = registrations.size();
            int passed = 0;
            for (TestRegistration tr : registrations) {
                registrationByTestId.put(tr.getTest().getId(), tr);
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent() && Boolean.TRUE.equals(result.get().getPassed())) passed++;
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

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, overall));
        }
        return rows;
    }
}
