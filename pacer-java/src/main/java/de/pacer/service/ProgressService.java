package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.math.RoundingMode;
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
        // Demo-run enrollments never shape a participant's schedule or progression.
        return enrollments.stream()
                .filter(e -> e.getCourseRun().getStatus() == null || !"demo".equals(e.getCourseRun().getStatus()))
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .map(CourseRunEnrollment::getCourseRun)
                .toList();
    }

    /** Number of non-Demo course runs a user is enrolled in for the given course. */
    public int countRealRunEnrollments(User user, Course course) {
        return (int) courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId()).stream()
                .filter(e -> e.getCourseRun().getStatus() == null || !"demo".equals(e.getCourseRun().getStatus()))
                .count();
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
                case REGISTERED -> "registered";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_REGISTERED -> "Not yet due";
                case REGISTERED -> "Pending grade";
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
        // A recorded absence means the test was not taken: it is never a failure
        // and never awaiting a grade — it falls due exactly like a never-registered
        // test (requirement 2). Attendance is authoritative, whatever else is stored.
        if (result != null && !result.isAttended()) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (registration == null) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Registered or attended, but no pass/fail decision recorded yet. A score on
        // its own is not a decision (requirement 3).
        if (result == null || result.getPassed() == null) {
            return TestStatus.REGISTERED;
        }
        // Attended with a recorded decision: only here is a test passed or failed.
        if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
        return TestStatus.FAILED;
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
            // A staff-role participant never appears on any overview.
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

            // Test results aggregated by test number across every non-Demo run.
            Map<Long, TestAggregate> testAggregates = aggregateTestResults(user, course);
            int registered = 0, passed = 0, failed = 0;
            for (Test test : tests) {
                TestAggregate agg = testAggregates.get(test.getId());
                if (agg == null || agg.registration() == null) continue;
                registered++;
                // Only attended-and-graded results count as passed or failed;
                // an absent or ungraded test counts towards neither (requirements 1-2).
                if (agg.result() != null && agg.result().isAttended() && Boolean.TRUE.equals(agg.result().getPassed())) passed++;
                else if (agg.result() != null && agg.result().isAttended() && Boolean.FALSE.equals(agg.result().getPassed())) failed++;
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
                TestAggregate agg = testAggregates.get(test.getId());
                TestRegistration reg = agg == null ? null : agg.registration();
                TestResult result = agg == null ? null : agg.result();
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
                    goalsAchieved, totalGoals, registered, passed, failed, overall));
        }
        return rows;
    }

    // =========================================================================
    // Cross-run test aggregation
    // =========================================================================

    /**
     * A test's aggregate view across every (non-Demo) run the participant has ever
     * been enrolled in: the representative registration/result is the one with the
     * best outcome (passed beats failed beats merely-registered), so a test passed
     * in one run and failed or re-registered in another still reads as passed.
     */
    public record TestAggregate(Test test, TestRegistration registration, TestResult result) {}

    /**
     * Aggregates a participant's test registrations/results by test number across
     * every non-Demo run they have ever been enrolled in. Returns one entry per
     * course test; a test with no registrations has a null registration/result.
     */
    public Map<Long, TestAggregate> aggregateTestResults(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        Map<Long, List<TestRegistration>> byTestId = registrations.stream()
                .collect(Collectors.groupingBy(tr -> tr.getTest().getId()));

        Map<Long, TestAggregate> result = new HashMap<>();
        for (Test test : tests) {
            List<TestRegistration> regs = byTestId.getOrDefault(test.getId(), List.of());
            TestRegistration bestReg = null;
            TestResult bestResult = null;
            int bestRank = -1;
            for (TestRegistration tr : regs) {
                Optional<TestResult> r = testResultRepository.findByTestRegistration(tr);
                int rank = 0;
                // A result only outranks "nothing recorded" if the student actually
                // attended; an absent record is treated as not taken (requirement 2).
                if (r.isPresent() && r.get().isAttended()) {
                    if (Boolean.TRUE.equals(r.get().getPassed())) rank = 2;
                    else if (Boolean.FALSE.equals(r.get().getPassed())) rank = 1;
                }
                if (rank > bestRank) {
                    bestRank = rank;
                    bestReg = tr;
                    bestResult = r.orElse(null);
                }
            }
            result.put(test.getId(), new TestAggregate(test, bestReg, bestResult));
        }
        return result;
    }

    /**
     * A participant's next not-yet-passed test: the lowest-numbered test of the
     * course for which they have no recorded passing result. A passing result is
     * one where the participant attended and was graded as having passed; a test
     * that was failed, missed, or is merely registered-for or ungraded does not
     * count as passed. Returns null when the participant has passed every test.
     */
    public Test nextNotYetPassedTest(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, TestAggregate> testAggregates = aggregateTestResults(user, course);
        for (Test test : tests) {
            TestAggregate agg = testAggregates.get(test.getId());
            boolean passed = agg != null && agg.result() != null && agg.result().isAttended()
                    && Boolean.TRUE.equals(agg.result().getPassed());
            if (!passed) {
                return test;
            }
        }
        return null;
    }

    // =========================================================================
    // Course-run overview
    // =========================================================================

    /**
     * Per-participant row for one course run's overview. Mirrors the course-wide
     * overview row but is scoped to the run's roster, carries richer failure
     * metrics (total failed sittings, open failures on the current test, days
     * since the last attended test, and whether a registration lies ahead), the
     * participant's next not-yet-passed test, and the number of course runs they
     * are enrolled in.
     */
    public record CourseRunParticipantRow(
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
            Test nextTest,
            int openFailures,
            Long daysSinceLastAttended,
            boolean registeredAhead,
            ParticipantStatus status,
            int courseRunCount
    ) {}

    /** One row of the run overview's next-test summary: per test, how many of the
     *  run's participants have it up next and how many of those are on a second-or-
     *  later try. */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLaterTry
    ) {}

    /** The run overview page's data: the participant rows and the next-test summary. */
    public record CourseRunOverview(
            List<CourseRunParticipantRow> rows,
            List<NextTestSummaryRow> nextTestSummary
    ) {}

    public CourseRunOverview getCourseRunOverview(Course course, List<CourseRunEnrollment> enrollments) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        int totalGoals = 0;
        for (Unit unit : units) {
            totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
        }

        List<CourseRunParticipantRow> rows = new ArrayList<>();
        Map<Long, Integer> upNextByTestId = new HashMap<>();
        Map<Long, Integer> secondOrLaterByTestId = new HashMap<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            User user = enrollment.getUser();
            // A staff-role participant never appears on a run's overview.
            if (user.isStaff()) continue;

            CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
            String pace = cu != null ? cu.getPace() : "normal";

            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            int goalsAchieved = learningGoalProgressRepository.findByUserAndCourseId(user, course.getId()).size();

            // Test results aggregated by test number across every non-Demo run.
            Map<Long, TestAggregate> testAggregates = aggregateTestResults(user, course);
            int registered = 0, passed = 0;
            for (Test test : tests) {
                TestAggregate agg = testAggregates.get(test.getId());
                if (agg == null || agg.registration() == null) continue;
                registered++;
                // Only attended-and-graded results count as passed;
                // an absent or ungraded test counts towards neither (requirements 1-2).
                if (agg.result() != null && agg.result().isAttended() && Boolean.TRUE.equals(agg.result().getPassed())) passed++;
            }

            // Richer per-student metrics derived from every attended sitting.
            UserTestData testData = buildUserTestData(user, course, tests, now);

            // Each participant contributes to the next-test summary of exactly one
            // test (their next one), or none if they have passed every test.
            if (testData.nextTest() != null) {
                Long nextTestId = testData.nextTest().getId();
                upNextByTestId.merge(nextTestId, 1, Integer::sum);
                if (testData.failedSittingsByTestId().getOrDefault(nextTestId, 0) > 0) {
                    secondOrLaterByTestId.merge(nextTestId, 1, Integer::sum);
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
                TestAggregate agg = testAggregates.get(test.getId());
                TestRegistration reg = agg == null ? null : agg.registration();
                TestResult result = agg == null ? null : agg.result();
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

            int openFailures = testData.nextTest() != null
                    ? testData.failedSittingsByTestId().getOrDefault(testData.nextTest().getId(), 0)
                    : 0;
            int courseRunCount = countRealRunEnrollments(user, course);

            rows.add(new CourseRunParticipantRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, testData.totalFailures(),
                    testData.nextTest(), openFailures, testData.daysSinceLastAttended(),
                    testData.registeredAhead(), overall, courseRunCount));
        }

        List<NextTestSummaryRow> nextTestSummary = new ArrayList<>();
        for (Test test : tests) {
            nextTestSummary.add(new NextTestSummaryRow(test,
                    upNextByTestId.getOrDefault(test.getId(), 0),
                    secondOrLaterByTestId.getOrDefault(test.getId(), 0)));
        }
        return new CourseRunOverview(rows, nextTestSummary);
    }

    // =========================================================================
    // Per-student test-history metrics
    // =========================================================================

    /**
     * Per-student metrics derived from every recorded sitting across the course,
     * computed over the student's whole history in the course (every non-Demo run).
     * A "failed sitting" is a test the student attended and was graded as failing;
     * a no-show or an ungraded attendance is not a failure.
     */
    private record UserTestData(
            Map<Long, Integer> failedSittingsByTestId,
            int totalFailures,
            Test nextTest,
            Long daysSinceLastAttended,
            boolean registeredAhead
    ) {}

    private UserTestData buildUserTestData(User user, Course course, List<Test> tests, LocalDateTime now) {
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
        for (TestResult result : testResultRepository.findByUserAndCourseIdExcludingDemo(user, course.getId())) {
            resultByRegistrationId.put(result.getTestRegistration().getId(), result);
        }

        Map<Long, Integer> failedSittingsByTestId = new HashMap<>();
        int totalFailures = 0;
        LocalDate lastAttendedDate = null;
        boolean registeredAhead = false;

        Map<Long, Boolean> passedByTestId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            TestDate testDate = reg.getTestDate();

            // A registration for a date still in the future counts as "ahead".
            if (testDate.getScheduledAt().isAfter(now)) {
                registeredAhead = true;
            }

            TestResult result = resultByRegistrationId.get(reg.getId());
            if (result == null || !result.isAttended()) continue;

            LocalDate attendedDate = testDate.getScheduledAt().toLocalDate();
            if (lastAttendedDate == null || attendedDate.isAfter(lastAttendedDate)) {
                lastAttendedDate = attendedDate;
            }
            if (Boolean.TRUE.equals(result.getPassed())) {
                passedByTestId.put(reg.getTest().getId(), true);
            } else if (Boolean.FALSE.equals(result.getPassed())) {
                failedSittingsByTestId.merge(reg.getTest().getId(), 1, Integer::sum);
                totalFailures++;
            }
        }

        Long daysSinceLastAttended = null;
        if (lastAttendedDate != null) {
            daysSinceLastAttended = ChronoUnit.DAYS.between(lastAttendedDate, now.toLocalDate());
        }

        Test nextTest = null;
        for (Test test : tests) {
            if (!Boolean.TRUE.equals(passedByTestId.get(test.getId()))) {
                nextTest = test;
                break;
            }
        }

        return new UserTestData(failedSittingsByTestId, totalFailures, nextTest, daysSinceLastAttended, registeredAhead);
    }

    // =========================================================================
    // Student detail
    // =========================================================================

    /** One course run the student is or was enrolled in, with their sequence. */
    public record StudentCourseRun(CourseRun courseRun, int sequence) {}

    /** A unit the student has worked on. */
    public record StudentUnit(Unit unit, LocalDateTime startedAt, LocalDateTime finishedAt) {}

    /**
     * One test sitting: a registration together with its recorded result, if one
     * exists. The display strings are precomputed here so the template shows the
     * raw recorded facts — a no-show is "no" for attendance and never a pass or
     * fail, and a registration with no decision yet reads as "awaiting".
     */
    public record TestSitting(
            Test test,
            LocalDateTime testDate,
            String attendedText,
            String scoreText,
            String passFailText,
            String noteText
    ) {}

    /** Everything the instructor's student-detail page shows about one student. */
    public record StudentDetail(
            User user,
            String pace,
            int courseRunCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsPassed,
            int totalFailures,
            int openFailures,
            Long daysSinceLastAttended,
            boolean registeredAhead,
            Test nextTest,
            ParticipantStatus status,
            List<StudentCourseRun> courseRuns,
            List<StudentUnit> finishedUnits,
            List<StudentUnit> inProgressUnits,
            List<TestSitting> testSittings
    ) {}

    /** The student-detail page's data: headline figures, runs, units and test history. */
    public StudentDetail getStudentDetail(Course course, User student) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        CourseUser cu = courseUserRepository.findByUserAndCourse(student, course).orElse(null);
        String pace = cu != null ? cu.getPace() : "normal";

        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int started = 0, completed = 0;
        List<StudentUnit> finishedUnits = new ArrayList<>();
        List<StudentUnit> inProgressUnits = new ArrayList<>();
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) completed++;
            if (up.getFinishedAt() != null) {
                finishedUnits.add(new StudentUnit(up.getUnit(), up.getStartedAt(), up.getFinishedAt()));
            } else if (up.getStartedAt() != null) {
                inProgressUnits.add(new StudentUnit(up.getUnit(), up.getStartedAt(), null));
            }
        }
        finishedUnits.sort(Comparator.comparingInt(u -> u.unit().getRunningNumber()));
        inProgressUnits.sort(Comparator.comparingInt(u -> u.unit().getRunningNumber()));

        // Test results aggregated by test number across every non-Demo run.
        Map<Long, TestAggregate> testAggregates = aggregateTestResults(student, course);
        int registered = 0, passed = 0;
        for (Test test : tests) {
            TestAggregate agg = testAggregates.get(test.getId());
            if (agg == null || agg.registration() == null) continue;
            registered++;
            // Only attended-and-graded results count as passed.
            if (agg.result() != null && agg.result().isAttended() && Boolean.TRUE.equals(agg.result().getPassed())) passed++;
        }

        // Richer per-student metrics derived from every attended sitting.
        UserTestData testData = buildUserTestData(student, course, tests, now);

        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, student);
        int unitsOverdue = 0;
        for (Unit unit : units) {
            UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
            if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, student);
        int testsOverdue = 0;
        for (Test test : tests) {
            TestAggregate agg = testAggregates.get(test.getId());
            TestRegistration reg = agg == null ? null : agg.registration();
            TestResult result = agg == null ? null : agg.result();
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

        int openFailures = testData.nextTest() != null
                ? testData.failedSittingsByTestId().getOrDefault(testData.nextTest().getId(), 0)
                : 0;
        int courseRunCount = countRealRunEnrollments(student, course);

        // Course runs the student is enrolled in, in enrolment order.
        List<StudentCourseRun> courseRuns = courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId())
                .stream()
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .map(e -> new StudentCourseRun(e.getCourseRun(), e.getSequence()))
                .toList();

        // Test history: one sitting per registration across the whole history.
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdWithDetails(student, course.getId());
        Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
        for (TestResult result : testResultRepository.findByUserAndCourseId(student, course.getId())) {
            resultByRegistrationId.put(result.getTestRegistration().getId(), result);
        }
        List<TestSitting> sittings = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            TestResult result = resultByRegistrationId.get(reg.getId());
            sittings.add(new TestSitting(reg.getTest(), reg.getTestDate().getScheduledAt(),
                    attendedText(result), scoreText(result), passFailText(result), noteText(result)));
        }
        sittings.sort(Comparator.comparing(TestSitting::testDate));

        return new StudentDetail(student, pace, courseRunCount, started, completed, totalUnits,
                registered, passed, testData.totalFailures(), openFailures,
                testData.daysSinceLastAttended(), testData.registeredAhead(),
                testData.nextTest(), overall, courseRuns, finishedUnits, inProgressUnits, sittings);
    }

    /** "yes" / "no" for a recorded attendance; null when nothing is recorded. */
    private static String attendedText(TestResult result) {
        if (result == null) return null;
        return result.isAttended() ? "yes" : "no";
    }

    /** The score as a clean percentage string; null when none is recorded. */
    private static String scoreText(TestResult result) {
        if (result == null || result.getPercentage() == null) return null;
        BigDecimal bd = BigDecimal.valueOf(result.getPercentage()).setScale(2, RoundingMode.HALF_UP).stripTrailingZeros();
        return bd.toPlainString();
    }

    /**
     * "passed" / "failed" for a recorded decision, "awaiting" when nothing has
     * been decided yet, and null for a recorded no-show — attendance is
     * authoritative, so an absence is never shown as a pass or fail.
     */
    private static String passFailText(TestResult result) {
        if (result == null) return "awaiting";
        if (!result.isAttended()) return null;
        if (result.getPassed() == null) return "awaiting";
        return Boolean.TRUE.equals(result.getPassed()) ? "passed" : "failed";
    }

    /** The recorded note, or null when empty. */
    private static String noteText(TestResult result) {
        if (result == null || result.getNotes() == null || result.getNotes().isBlank()) return null;
        return result.getNotes().trim();
    }
}
