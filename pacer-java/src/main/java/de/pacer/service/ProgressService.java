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

    // Attendance is authoritative (see spec "attended-and-graded-as-fail"). A test is
    // PASSED/FAILED only when the student is recorded as having attended AND a pass/fail
    // has been recorded. An absence — or a graded outcome recorded with no attendance —
    // is treated as a test that was not taken: NOT_REGISTERED before the due date, OVERDUE
    // after it. A registered-or-attended test with no pass/fail yet is awaiting a grade
    // (REGISTERED), never failed and never overdue.
    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);

        if (result != null && result.isAttended()) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
            // Attended but not yet graded -> awaiting a grade.
            return TestStatus.REGISTERED;
        }

        if (result != null) {
            // A result exists but the student was recorded absent: the test was not taken.
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        if (registration != null) {
            // Registered, nothing recorded yet -> awaiting a grade, never overdue.
            return TestStatus.REGISTERED;
        }

        // Never registered.
        return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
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

    // Aggregation rank for a test's outcome: passed (2) beats failed (1) beats
    // not-yet-resolved (0). Used to fold several registrations for the same test number
    // (e.g. a retake in a later run) into one per-test outcome. Attendance is
    // authoritative: a pass/fail recorded without attendance is not an outcome (rank 0),
    // so a stray graded-but-absent record never counts as passed or failed.
    private static int resultRank(TestResult result) {
        if (result == null || !result.isAttended()) return 0;
        if (Boolean.TRUE.equals(result.getPassed())) return 2;
        if (Boolean.FALSE.equals(result.getPassed())) return 1;
        return 0;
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

        // Runs marked Demo never contribute to progression figures (Requirement 6):
        // a result recorded in a Demo run is left out of every aggregate below.
        Set<Long> demoRunIds = new HashSet<>();
        for (CourseRun run : courseRunRepository.findByCourseOrderByStartDate(course)) {
            if ("demo".equalsIgnoreCase(run.getStatus())) demoRunIds.add(run.getId());
        }

        List<ParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            // Staff-role users never appear on any overview (Requirement 6).
            if (user.isStaff()) continue;
            String pace = cu.getPace();

            // Course runs the participant is enrolled in, excluding Demo runs (Requirement 5/6).
            int courseRunsCount = 0;
            for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunsCount++;
            }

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

            // Aggregate test results by test number across every non-Demo run the
            // participant has ever been enrolled in (Requirements 2, 3). Per test we
            // keep the best outcome (passed beats failed beats registered), so a retake
            // that passes in a later run counts the test as passed, not failed.
            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            Map<Long, TestResult> resultByTestId = new HashMap<>();
            Map<Long, Integer> bestRankByTestId = new HashMap<>();
            for (TestRegistration tr : registrations) {
                if (demoRunIds.contains(tr.getTestDate().getCourseRun().getId())) continue;
                Long testId = tr.getTest().getId();
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                int rank = resultRank(result);
                Integer prev = bestRankByTestId.get(testId);
                if (prev == null || rank > prev) {
                    bestRankByTestId.put(testId, rank);
                    registrationByTestId.put(testId, tr);
                    resultByTestId.put(testId, result);
                }
            }
            Set<Long> passedTestIds = new HashSet<>();
            int registered = registrationByTestId.size();
            int passed = 0;
            int failed = 0;
            for (Map.Entry<Long, Integer> entry : bestRankByTestId.entrySet()) {
                if (entry.getValue() == 2) { passed++; passedTestIds.add(entry.getKey()); }
                else if (entry.getValue() == 1) failed++;
            }

            // Next unit: the first unit (in running order) the participant has not
            // yet completed. Next test: the first test they have not yet passed.
            String nextUnit = null;
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit.getTitle();
                    break;
                }
            }
            String nextTest = null;
            for (Test test : tests) {
                if (!passedTestIds.contains(test.getId())) {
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
                TestResult result = resultByTestId.get(test.getId());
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

            rows.add(new ParticipantOverviewRow(user, pace, courseRunsCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall));
        }
        return rows;
    }

    // =========================================================================
    // Course-run overview (richer per-student test metrics + next-test summary)
    // =========================================================================

    public record RunParticipantRow(
            User user,
            String pace,
            int courseRunsCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsPassed,
            int testFailures,          // total failed sittings across all tests/runs
            Integer openFailures,      // failed sittings of next test; null when no next test
            Long daysSinceLastAttended, // whole days since last attended test; null if never
            boolean registeredAhead,   // has a registration for a future date
            ParticipantStatus status
    ) {}

    public record NextTestSummaryRow(
            int testNumber,
            String testTitle,
            int upNext,
            int secondOrLaterTry
    ) {}

    public record RunOverview(
            List<RunParticipantRow> rows,
            List<NextTestSummaryRow> summary
    ) {}

    // A failed sitting: a test the student attended and was graded as failing.
    private static boolean isFailedSitting(TestResult result) {
        return result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed());
    }

    /**
     * Builds the run overview: a per-participant row with the richer test metrics
     * (total failed sittings, open failures of the next test, days since last
     * attended, registered-ahead mark) plus a run-wide next-test summary. Every
     * figure is derived over the participant's whole (non-Demo) history in the
     * course, consistent with {@link #getInstructorOverview}.
     */
    public RunOverview getRunOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = LocalDate.now();

        Set<Long> demoRunIds = new HashSet<>();
        for (CourseRun run : courseRunRepository.findByCourseOrderByStartDate(course)) {
            if ("demo".equalsIgnoreCase(run.getStatus())) demoRunIds.add(run.getId());
        }

        // Next-test summary accumulators, keyed by test id.
        Map<Long, Integer> upNextByTestId = new HashMap<>();
        Map<Long, Integer> secondTryByTestId = new HashMap<>();
        for (Test test : tests) {
            upNextByTestId.put(test.getId(), 0);
            secondTryByTestId.put(test.getId(), 0);
        }

        List<RunParticipantRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;
            String pace = cu.getPace();

            int courseRunsCount = 0;
            for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunsCount++;
            }

            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            Map<Long, Integer> bestRankByTestId = new HashMap<>();
            Map<Long, Integer> failedSittingsByTestId = new HashMap<>();
            int testFailures = 0;
            boolean registeredAhead = false;
            LocalDateTime lastAttendedAt = null;
            for (TestRegistration tr : registrations) {
                if (demoRunIds.contains(tr.getTestDate().getCourseRun().getId())) continue;
                Long testId = tr.getTest().getId();
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                int rank = resultRank(result);
                Integer prev = bestRankByTestId.get(testId);
                if (prev == null || rank > prev) bestRankByTestId.put(testId, rank);

                if (isFailedSitting(result)) {
                    testFailures++;
                    failedSittingsByTestId.merge(testId, 1, Integer::sum);
                }
                if (result != null && result.isAttended()) {
                    LocalDateTime scheduledAt = tr.getTestDate().getScheduledAt();
                    if (lastAttendedAt == null || scheduledAt.isAfter(lastAttendedAt)) lastAttendedAt = scheduledAt;
                }
                if (tr.getTestDate().getScheduledAt().isAfter(now)) registeredAhead = true;
            }

            Set<Long> passedTestIds = new HashSet<>();
            int registered = bestRankByTestId.size();
            int passed = 0;
            for (Map.Entry<Long, Integer> entry : bestRankByTestId.entrySet()) {
                if (entry.getValue() == 2) { passed++; passedTestIds.add(entry.getKey()); }
            }

            // Next test: lowest-numbered test with no recorded passing result.
            Test nextTest = null;
            for (Test test : tests) {
                if (!passedTestIds.contains(test.getId())) { nextTest = test; break; }
            }

            Integer openFailures = null;
            if (nextTest != null) {
                openFailures = failedSittingsByTestId.getOrDefault(nextTest.getId(), 0);
                upNextByTestId.merge(nextTest.getId(), 1, Integer::sum);
                if (openFailures > 0) secondTryByTestId.merge(nextTest.getId(), 1, Integer::sum);
            }

            Long daysSinceLastAttended = lastAttendedAt == null
                    ? null
                    : ChronoUnit.DAYS.between(lastAttendedAt.toLocalDate(), today);

            ParticipantStatus overall = computeOverallStatus(course, pace, user, units, tests, now);

            rows.add(new RunParticipantRow(user, pace, courseRunsCount, started, completed, totalUnits,
                    registered, passed, testFailures, openFailures, daysSinceLastAttended, registeredAhead, overall));
        }

        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test test : tests) {
            summary.add(new NextTestSummaryRow(test.getRunningNumber(), test.getTitle(),
                    upNextByTestId.get(test.getId()), secondTryByTestId.get(test.getId())));
        }

        return new RunOverview(rows, summary);
    }

    // =========================================================================
    // Student detail (read-only, one participant's whole history in the course)
    // =========================================================================

    public record StudentRunEntry(
            String title,
            LocalDate startDate,
            LocalDate endDate,
            String status,
            String statusLabel,
            int sequence
    ) {}

    /** A finished or in-progress unit. {@code finishedAt} is null while in progress. */
    public record StudentUnitEntry(
            int number,
            String title,
            LocalDateTime finishedAt
    ) {}

    /**
     * One test registration together with its recorded result, if any. When
     * {@code hasResult} is false the sitting is still awaiting a result and the
     * recorded fields are unset.
     */
    public record StudentSittingEntry(
            int testNumber,
            String testTitle,
            LocalDateTime testDate,
            boolean hasResult,
            boolean attended,
            Double score,
            Boolean passed,
            String note
    ) {}

    public record StudentStats(
            int courseRunsCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsPassed,
            int testFailures,
            Integer openFailures,       // failed sittings of next test; null when no next test
            Long daysSinceLastAttended, // whole days since last attended test; null if never
            boolean registeredAhead,
            String nextTest,            // number + title of next not-yet-passed test; null when all passed
            ParticipantStatus status
    ) {}

    public record StudentDetail(
            User user,
            String pace,
            StudentStats stats,
            List<StudentRunEntry> runs,
            List<StudentUnitEntry> finishedUnits,
            List<StudentUnitEntry> inProgressUnits,
            List<StudentSittingEntry> sittings
    ) {}

    /**
     * Gathers, over the participant's whole history in the course, the same headline
     * figures the run overview shows, the runs they are enrolled in, their finished and
     * in-progress units, and their complete test history. Read-only; changes nothing.
     * The aggregate figures exclude Demo runs, consistent with {@link #getRunOverview}.
     */
    @org.springframework.transaction.annotation.Transactional(readOnly = true)
    public StudentDetail getStudentDetail(Course course, User user, String pace) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = LocalDate.now();

        Set<Long> demoRunIds = new HashSet<>();
        for (CourseRun run : courseRunRepository.findByCourseOrderByStartDate(course)) {
            if ("demo".equalsIgnoreCase(run.getStatus())) demoRunIds.add(run.getId());
        }

        // Course runs the participant is enrolled in, in enrollment order. The
        // headline count excludes Demo runs, matching the run overview.
        List<CourseRunEnrollment> enrollments =
                new ArrayList<>(courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId()));
        enrollments.sort(Comparator.comparingInt(CourseRunEnrollment::getSequence));
        List<StudentRunEntry> runEntries = new ArrayList<>();
        int courseRunsCount = 0;
        for (CourseRunEnrollment e : enrollments) {
            CourseRun r = e.getCourseRun();
            if (!"demo".equalsIgnoreCase(r.getStatus())) courseRunsCount++;
            runEntries.add(new StudentRunEntry(r.getTitle(), r.getStartDate(), r.getEndDate(),
                    r.getStatus(), r.getStatusLabel(), e.getSequence()));
        }

        // Finished and in-progress units, in running order.
        List<UnitProgress> unitProgresses =
                new ArrayList<>(unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId()));
        unitProgresses.sort(Comparator.comparingInt(up -> up.getUnit().getRunningNumber()));
        int started = 0, completed = 0;
        List<StudentUnitEntry> finishedUnits = new ArrayList<>();
        List<StudentUnitEntry> inProgressUnits = new ArrayList<>();
        for (UnitProgress up : unitProgresses) {
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) {
                completed++;
                finishedUnits.add(new StudentUnitEntry(up.getUnit().getRunningNumber(),
                        up.getUnit().getTitle(), up.getFinishedAt()));
            } else if (up.getStartedAt() != null) {
                inProgressUnits.add(new StudentUnitEntry(up.getUnit().getRunningNumber(),
                        up.getUnit().getTitle(), null));
            }
        }

        // Test history — one sitting per registration — plus the aggregate test
        // figures (which exclude Demo runs).
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseId(user, course.getId());
        List<StudentSittingEntry> sittings = new ArrayList<>();
        Map<Long, Integer> bestRankByTestId = new HashMap<>();
        Map<Long, Integer> failedSittingsByTestId = new HashMap<>();
        int testFailures = 0;
        boolean registeredAhead = false;
        LocalDateTime lastAttendedAt = null;
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            Test t = tr.getTest();
            LocalDateTime scheduledAt = tr.getTestDate().getScheduledAt();
            boolean hasResult = result != null;
            sittings.add(new StudentSittingEntry(t.getRunningNumber(), t.getTitle(), scheduledAt,
                    hasResult,
                    hasResult && result.isAttended(),
                    hasResult ? result.getScore() : null,
                    hasResult ? result.getPassed() : null,
                    hasResult ? result.getNotes() : null));

            if (demoRunIds.contains(tr.getTestDate().getCourseRun().getId())) continue;
            Long testId = t.getId();
            int rank = resultRank(result);
            Integer prev = bestRankByTestId.get(testId);
            if (prev == null || rank > prev) bestRankByTestId.put(testId, rank);
            if (isFailedSitting(result)) {
                testFailures++;
                failedSittingsByTestId.merge(testId, 1, Integer::sum);
            }
            if (result != null && result.isAttended()
                    && (lastAttendedAt == null || scheduledAt.isAfter(lastAttendedAt))) {
                lastAttendedAt = scheduledAt;
            }
            if (scheduledAt.isAfter(now)) registeredAhead = true;
        }
        sittings.sort(Comparator.comparing(StudentSittingEntry::testDate)
                .thenComparingInt(StudentSittingEntry::testNumber));

        Set<Long> passedTestIds = new HashSet<>();
        int registered = bestRankByTestId.size();
        int passed = 0;
        for (Map.Entry<Long, Integer> entry : bestRankByTestId.entrySet()) {
            if (entry.getValue() == 2) { passed++; passedTestIds.add(entry.getKey()); }
        }

        Test nextTest = null;
        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) { nextTest = test; break; }
        }
        Integer openFailures = nextTest == null
                ? null
                : failedSittingsByTestId.getOrDefault(nextTest.getId(), 0);
        String nextTestTitle = nextTest == null
                ? null
                : nextTest.getRunningNumber() + ". " + nextTest.getTitle();

        Long daysSinceLastAttended = lastAttendedAt == null
                ? null
                : ChronoUnit.DAYS.between(lastAttendedAt.toLocalDate(), today);

        ParticipantStatus overall = computeOverallStatus(course, pace, user, units, tests, now);

        StudentStats stats = new StudentStats(courseRunsCount, started, completed, totalUnits,
                registered, passed, testFailures, openFailures, daysSinceLastAttended,
                registeredAhead, nextTestTitle, overall);

        return new StudentDetail(user, pace, stats, runEntries, finishedUnits, inProgressUnits, sittings);
    }

    // Overall participant status (On track / Behind / At risk) — same rule as the
    // instructor overview, factored out for reuse by the run overview.
    private ParticipantStatus computeOverallStatus(Course course, String pace, User user,
                                                   List<Unit> units, List<Test> tests, LocalDateTime now) {
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : unitProgresses) progressByUnitId.put(up.getUnit().getId(), up);

        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
        int unitsOverdue = 0;
        for (Unit unit : units) {
            UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
            if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
        }

        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
        Set<Long> demoRunIds = new HashSet<>();
        for (CourseRun run : courseRunRepository.findByCourseOrderByStartDate(course)) {
            if ("demo".equalsIgnoreCase(run.getStatus())) demoRunIds.add(run.getId());
        }
        Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
        Map<Long, TestResult> resultByTestId = new HashMap<>();
        Map<Long, Integer> bestRankByTestId = new HashMap<>();
        for (TestRegistration tr : registrations) {
            if (demoRunIds.contains(tr.getTestDate().getCourseRun().getId())) continue;
            Long testId = tr.getTest().getId();
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            int rank = resultRank(result);
            Integer prev = bestRankByTestId.get(testId);
            if (prev == null || rank > prev) {
                bestRankByTestId.put(testId, rank);
                registrationByTestId.put(testId, tr);
                resultByTestId.put(testId, result);
            }
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
        int testsOverdue = 0;
        for (Test test : tests) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            TestResult result = resultByTestId.get(test.getId());
            TestStatus status = calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
            if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdue++;
        }

        if (unitsOverdue >= 4 || testsOverdue >= 2) return ParticipantStatus.RED;
        if (unitsOverdue >= 2 || testsOverdue >= 1) return ParticipantStatus.YELLOW;
        return ParticipantStatus.GREEN;
    }
}
