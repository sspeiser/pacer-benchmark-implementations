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
    private final CourseUserRepository courseUserRepository;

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
                           CourseUserRepository courseUserRepository) {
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
        this.courseUserRepository = courseUserRepository;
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
        boolean overdue = dueDate != null && now.isAfter(dueDate);

        // No registration — same logic as before: NOT_REGISTERED until deadline passes
        if (registration == null) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // If no result has been recorded at all, the test is "awaiting recording"
        // Spec: A registered test that hasn't been recorded yet stays as REGISTERED
        // even past due date — it's not considered overdue until recorded.
        if (result == null) {
            return TestStatus.REGISTERED;
        }

        // Passed is unchanged: any explicit pass result wins
        if (Boolean.TRUE.equals(result.getPassed())) {
            return TestStatus.PASSED;
        }

        // FAILED requires BOTH attended AND a failing grade.
        // Spec: "A test is Failed ONLY when attended AND graded as fail."
        if (result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
            return TestStatus.FAILED;
        }

        // Attended but no pass/fail recorded → "awaiting a grade", never OVERDUE.
        // Spec: "Tests with no pass/fail recorded are 'awaiting a grade', not
        // Failed or Overdue. This applies even past the test date itself."
        if (result.isAttended()) {
            return TestStatus.REGISTERED;
        }

        // Explicit absent (attended=false) past deadline → OVERDUE
        if (overdue) {
            return TestStatus.OVERDUE;
        }

        // Before due date: still registered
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
            int courseRunsCount,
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
            ParticipantStatus status
    ) {}

    /** Record for the course-run overview page with enriched per-student metrics. */
    public record CourseRunParticipantRow(
            User user,
            int courseRunsCount,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            int testsRegistered,
            // Requirement 1: Total failed sittings across all tests and all runs
            int testFailures,
            // Requirement 2: Failed sittings of the next test only; null if no next test (passed everything)
            Integer openFailures,
            // Requirement 3: Days since last attended test; null if never attended
            Long daysSinceLastAttended,
            // Requirement 4: Whether they have any registration scheduled in the future
            boolean registeredAhead,
            // Internal: the next test (for summary computation), or null if passed everything
            Test nextTest,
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

            // Requirement 6: staff-role users never appear on any overview
            if (user.isStaff()) continue;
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

            // Requirement 5: Course runs count — number of non-Demo enrollments across all runs
            long courseRunsCount = courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(user, course.getId());

            // Requirement 6: exclude Demo-run test registrations from aggregation
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            int registered = registrations.size();
            int passed = 0, failed = 0;
            for (TestRegistration tr : registrations) {
                registrationByTestId.put(tr.getTest().getId(), tr);
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    if (Boolean.TRUE.equals(result.get().getPassed())) passed++;
                    // Spec: "a test only counts as Failed when attended AND graded as fail"
                    else if (Boolean.FALSE.equals(result.get().getPassed()) && result.get().isAttended()) failed++;
                }
            }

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
                TestRegistration reg = registrationByTestId.get(test.getId());
                boolean passedThis = reg != null && testResultRepository.findByTestRegistration(reg)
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

            rows.add(new ParticipantOverviewRow(user, pace, (int) courseRunsCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall));
        }
        return rows;
    }

    /**
     * Record that summarizes next-test distribution for the next-test summary table.
     */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLaterTry
    ) {}

    // =========================================================================
    // Course-run overview with enriched per-student metrics
    // =========================================================================

    /**
     * Returns a row for each participant in the given run, with the enriched
     * metrics (test failures, open failures, days since last attended,
     * registered ahead) computed over their whole course history.
     */
    public List<CourseRunParticipantRow> getCourseRunOverviewRows(
            Course course, CourseRun run, List<User> participantUsers) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now(BERLIN);

        List<CourseRunParticipantRow> rows = new ArrayList<>();
        for (User user : participantUsers) {
            // Requirement 6: staff-role users never appear on any overview
            if (user.isStaff()) continue;

            // Course runs count — non-Demo enrollments across all runs
            long courseRunsCount = courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(user, course.getId());

            // Unit progress
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getFinishedAt() != null) completed++;
            }

            // Test registrations and results — exclude Demo runs for aggregation
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            int registered = registrations.size();
            int passed = 0;
            for (TestRegistration tr : registrations) {
                registrationByTestId.put(tr.getTest().getId(), tr);
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent() && Boolean.TRUE.equals(result.get().getPassed())) {
                    passed++;
                }
            }

            // Requirement 1: Total test failures — count all failed sittings across all tests
            int testFailures = (int) testResultRepository.countFailedSittingsByUserAndCourse(user, course.getId());

            // Determine next test: lowest-numbered test without a passing result
            Test nextTest = null;
            for (Test test : tests) {
                boolean passedThis = registrationByTestId.containsKey(test.getId()) &&
                        testResultRepository.findByTestRegistration(registrationByTestId.get(test.getId()))
                                .map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false);
                if (!passedThis) {
                    nextTest = test;
                    break;
                }
            }

            // Requirement 2: Open failures — failed sittings of the next test only
            Integer openFailures = null;
            if (nextTest != null) {
                long failuresOfNextTest = testResultRepository.countFailedSittingsByUserAndTest(user, nextTest.getId());
                openFailures = (int) failuresOfNextTest;
            } else {
                // Passed everything — no next test
                openFailures = null;
            }

            // Requirement 3: Days since last attended test
            Long daysSinceLastAttended = null;
            LocalDateTime mostRecentAttended = testResultRepository.findMostRecentAttendedTestDate(user, course.getId());
            if (mostRecentAttended != null) {
                LocalDate lastAttendedDate = mostRecentAttended.toLocalDate();
                LocalDate today = LocalDate.now(BERLIN);
                daysSinceLastAttended = java.time.temporal.ChronoUnit.DAYS.between(lastAttendedDate, today);
            }

            // Requirement 4: Registered ahead — any registration with future date?
            boolean registeredAhead = testResultRepository.hasFutureRegistration(user, course.getId(), now);

            // Compute overall status (same logic as before)
            String pace = getPaceForUser(course, user);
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

            rows.add(new CourseRunParticipantRow(
                    user, (int) courseRunsCount, completed, totalUnits, passed, registered,
                    testFailures, openFailures, daysSinceLastAttended, registeredAhead, nextTest, overall
            ));
        }
        return rows;
    }

    private String getPaceForUser(Course course, User user) {
        return courseUserRepository.findByUserAndCourse(user, course)
                .map(CourseUser::getPace)
                .orElse("normal");
    }

    /**
     * Requirement 6: Compute the next-test summary for a run's participants.
     * For each test in the course, count:
     * - upNext: how many have this as their next test
     * - secondOrLaterTry: of those with this as next test, how many have at least one failed sitting of it
     */
    public List<NextTestSummaryRow> getCourseRunNextTestSummary(
            Course course, List<CourseRunParticipantRow> participantRows) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, NextTestSummaryRow> summaryByTestId = new LinkedHashMap<>();

        // Initialize all tests with zero counts
        for (Test test : tests) {
            summaryByTestId.put(test.getId(), new NextTestSummaryRow(test, 0, 0));
        }

        // Count per participant
        for (CourseRunParticipantRow row : participantRows) {
            if (row.nextTest() != null) {
                Long testId = row.nextTest().getId();
                NextTestSummaryRow existing = summaryByTestId.get(testId);
                if (existing != null) {
                    int newUpNext = existing.upNext() + 1;
                    // Check if this participant has at least one failed sitting of this test
                    long failedSittings = testResultRepository.countFailedSittingsByUserAndTest(
                            row.user(), testId);
                    int newSecondOrLaterTry = existing.secondOrLaterTry();
                    if (failedSittings > 0) {
                        newSecondOrLaterTry++;
                    }
                    summaryByTestId.put(testId, new NextTestSummaryRow(existing.test(), newUpNext, newSecondOrLaterTry));
                }
            }
        }

        return new ArrayList<>(summaryByTestId.values());
    }
}
