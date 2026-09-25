package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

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
    private final CourseUserRepository courseUserRepositorySvc;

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
                           CourseUserRepository courseUserRepositorySvc) {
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
        this.courseUserRepositorySvc = courseUserRepositorySvc;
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

    /** Run-scoped participant row with extra fields (testsFailed, nextUnit, nextTest, courseRunsCount). */
    public record RunParticipantOverviewRow(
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

    /**
     * Returns participant overview rows scoped to a single course run.
     * Only participants enrolled in this run are listed (excluding staff users
     * and Demo-run enrollments); their progress figures are computed across
     * the whole course — aggregated by test number across every run they have
     * ever been enrolled in.
     */
    @Transactional(readOnly = true)
    public List<RunParticipantOverviewRow> getRunParticipantOverview(Course course, CourseRun run) {
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);

        // Filter out staff users (Requirement 6).
        enrollments = enrollments.stream()
                .filter(e -> !e.getUser().isStaff())
                .toList();

        // Gather the CourseUser records for these enrolled users so we can read their pace.
        List<de.pacer.domain.CourseUser> participants = new ArrayList<>();
        for (CourseRunEnrollment cre : enrollments) {
            courseUserRepositorySvc.findByUserAndCourse(cre.getUser(), course).ifPresent(participants::add);
        }

        // Compute base rows using the existing method.
        List<ParticipantOverviewRow> baseRows = getInstructorOverview(course, participants);

        // Pre-fetch units and tests for next-unit/next-test lookup.
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // Build a set of user IDs in the base rows (for fast lookup).
        java.util.Set<Long> userIdsInBaseRows = baseRows.stream()
                .map(r -> r.user().getId())
                .collect(java.util.HashSet::new, java.util.Set::add, java.util.Set::addAll);

        List<RunParticipantOverviewRow> result = new ArrayList<>();
        for (ParticipantOverviewRow base : baseRows) {
            User user = base.user();

            // Gather progress details for this user.
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
            }

            // Aggregate test results across ALL runs by test number.
            // For each test, check every registration to see if ANY have passed.
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Map<Long, Boolean> testPassedByTestId = new HashMap<>();  // true if any registration for this test has passed
            Map<Long, Boolean> testHasResultByTestId = new HashMap<>();  // true if any registration has a result
            int testsFailed = 0;
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                Optional<TestResult> trResult = testResultRepository.findByTestRegistration(tr);
                if (trResult.isPresent()) {
                    testHasResultByTestId.merge(testId, true, (a, b) -> a || b);
                    if (Boolean.TRUE.equals(trResult.get().getPassed())) {
                        testPassedByTestId.merge(testId, true, (a, b) -> a || b);
                    } else if (Boolean.FALSE.equals(trResult.get().getPassed()) && !Boolean.TRUE.equals(testPassedByTestId.getOrDefault(testId, false))) {
                        // Only count as failed if no passing result exists for this test yet.
                        // We'll finalize the count below.
                    }
                }
            }
            // Count tests that have a result but never passed (failed).
            for (Map.Entry<Long, Boolean> entry : testHasResultByTestId.entrySet()) {
                if (!Boolean.TRUE.equals(testPassedByTestId.getOrDefault(entry.getKey(), false))) {
                    testsFailed++;
                }
            }

            // Build registration lookup for next-test calculation.
            Map<Long, List<TestRegistration>> registrationsByTestId = new HashMap<>();
            for (TestRegistration tr : registrations) {
                registrationsByTestId.computeIfAbsent(tr.getTest().getId(), k -> new ArrayList<>()).add(tr);
            }

            // Next unit: first unit (by runningNumber) that is not completed.
            String nextUnit = null;
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }

            // Next test: first test (by runningNumber) that has not been passed in any registration.
            String nextTest = null;
            for (Test test : tests) {
                List<TestRegistration> regsForTest = registrationsByTestId.get(test.getId());
                boolean anyPassed = false;
                if (regsForTest != null) {
                    for (TestRegistration reg : regsForTest) {
                        Optional<TestResult> tr = testResultRepository.findByTestRegistration(reg);
                        if (tr.isPresent() && Boolean.TRUE.equals(tr.get().getPassed())) {
                            anyPassed = true;
                            break;
                        }
                    }
                }
                if (!anyPassed) {
                    nextTest = test.getTitle();
                    break;
                }
            }

            // Course runs count: number of non-Demo runs the user is enrolled in.
            int courseRunsCount = (int) courseRunEnrollmentRepository.countNonDemoEnrollmentsByUserAndCourseId(user, course.getId());

            result.add(new RunParticipantOverviewRow(
                    base.user(), base.pace(), base.unitsStarted(), base.unitsCompleted(),
                    base.totalUnits(), base.goalsAchieved(), base.totalGoals(),
                    base.testsRegistered(), base.testsPassed(), testsFailed,
                    nextUnit, nextTest, base.status(),
                    courseRunsCount
            ));
        }
        return result;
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
            Set<Long> testIdsWithResult = new HashSet<>();
            Set<Long> testIdsPassed = new HashSet<>();
            Map<Long, List<TestRegistration>> registrationsByTestId = new HashMap<>();
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                registrationByTestId.put(testId, tr);
                registrationsByTestId.computeIfAbsent(testId, k -> new ArrayList<>()).add(tr);
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    testIdsWithResult.add(testId);
                    if (Boolean.TRUE.equals(result.get().getPassed())) {
                        testIdsPassed.add(testId);
                    }
                }
            }
            int registered = testIdsWithResult.size();
            int passed = testIdsPassed.size();

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                // Cross-run aggregation: check ALL registrations for this test.
                List<TestRegistration> regsForTest = registrationsByTestId.get(test.getId());
                boolean anyPassed = false;
                boolean hasAnyResult = false;
                if (regsForTest != null) {
                    for (TestRegistration reg : regsForTest) {
                        Optional<TestResult> trResult = testResultRepository.findByTestRegistration(reg);
                        if (trResult.isPresent()) {
                            hasAnyResult = true;
                            if (Boolean.TRUE.equals(trResult.get().getPassed())) {
                                anyPassed = true;
                                break;
                            }
                        }
                    }
                }
                // A test counts as "overdue" for the status if it failed or was due and not completed.
                boolean isFailed = hasAnyResult && !anyPassed;
                TestStatus status;
                if (anyPassed) {
                    status = TestStatus.PASSED;
                } else if (isFailed) {
                    status = TestStatus.FAILED;
                } else {
                    // Not yet passed and no result — check if overdue.
                    LocalDateTime due = testSchedule.get(test.getId());
                    boolean overdue = due != null && now.isAfter(due);
                    status = overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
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

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, overall));
        }
        return rows;
    }
}
