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
                           UserRepository userRepository) {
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
            int courseRunsCount,
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean hasUpcomingRegistration,
            Long nextTestId
    ) {}

    /** Summary of next-test distribution for a single test. */
    public record NextTestSummaryRow(
            Test test,
            int upNextCount,
            int retryCount
    ) {}

    /** Data needed for the run overview page. */
    public record RunOverviewData(
            List<ParticipantOverviewRow> rows,
            Map<Long, NextTestSummaryRow> summaryByTestId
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
                    goalsAchieved, totalGoals, agg.testsRegistered(), agg.testsPassed(), agg.testsFailed(), nextUnit, nextTest, overall, courseRunsCount,
                    0, null, null, false, null));
        }
        return rows;
    }

    /** Build participant rows and next-test summary for a single course run. */
    public RunOverviewData getRunOverviewData(Course course, CourseRun run, List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = LocalDate.now(ProgressService.BERLIN);

        // Precompute goal counts per unit
        int totalGoals = 0;
        Map<Long, Integer> goalCountByUnit = new HashMap<>();
        for (Unit unit : units) {
            int count = learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
            goalCountByUnit.put(unit.getId(), count);
            totalGoals += count;
        }

        // Precompute: all registrations in this run, grouped by user and test.
        Map<Long, List<TestRegistration>> regsInRunByUser = new HashMap<>();
        for (TestRegistration tr : testRegistrationRepository.findByCourseRunIdWithAllDetails(run.getId())) {
            regsInRunByUser.computeIfAbsent(tr.getUser().getId(), k -> new ArrayList<>()).add(tr);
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
            Test nextTestObj = null;
            for (Test test : tests) {
                boolean passedThis = registrationByTestId.containsKey(test.getId())
                        && testResultRepository.findByTestRegistration(registrationByTestId.get(test.getId()))
                                .map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false);
                if (!passedThis) {
                    nextTest = test.getTitle();
                    nextTestObj = test;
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

            int courseRunsCount = countNonDemoRuns(user, course);

            // ---- NEW METRICS (whole history in the course) ----
            List<TestRegistration> allRegs = testRegistrationRepository.findByUserIdAndCourseIdWithTestDate(user.getId(), course.getId());

            // Total test failures: every attended & failed result across the entire course history.
            int totalFailures = 0;
            // Failed sittings per test ID (for open failures)
            Map<Long, Integer> failCountByTestId = new HashMap<>();
            // Most recent attended test date
            LocalDate lastAttendedDate = null;
            // Any upcoming registration?
            boolean hasUpcomingReg = false;

            for (TestRegistration tr : allRegs) {
                Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
                if (resultOpt.isPresent()) {
                    TestResult result = resultOpt.get();
                    if (result.isAttended()) {
                        // Count each attended+failed as a failure
                        if (Boolean.FALSE.equals(result.getPassed())) {
                            totalFailures++;
                            failCountByTestId.merge(tr.getTest().getId(), 1, Integer::sum);
                        }
                        // Track most recent attended date
                        LocalDate testDate = tr.getTestDate().getScheduledAt().toLocalDate();
                        if (lastAttendedDate == null || testDate.isAfter(lastAttendedDate)) {
                            lastAttendedDate = testDate;
                        }
                    }
                }
                // Check for upcoming registrations
                if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                    hasUpcomingReg = true;
                }
            }

            // Open failures: failed sittings of next test (null if no next test)
            Integer openFailures = null;
            if (nextTestObj != null) {
                openFailures = failCountByTestId.getOrDefault(nextTestObj.getId(), 0);
            }

            // Days since last attended
            Integer daysSinceLastAttended = null;
            if (lastAttendedDate != null) {
                daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(lastAttendedDate, today);
            }

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, agg.testsRegistered(), agg.testsPassed(), agg.testsFailed(), nextUnit, nextTest, overall, courseRunsCount,
                    totalFailures, openFailures, daysSinceLastAttended, hasUpcomingReg, nextTestObj != null ? nextTestObj.getId() : null));
        }

        // Build next-test summary: for each test, count how many participants have it as
        // their next test and how many of those have already failed at least one sitting.
        Map<Long, NextTestSummaryRow> summaryByTestId = new LinkedHashMap<>();
        for (Test test : tests) {
            int upNext = 0;
            int retry = 0;
            for (ParticipantOverviewRow row : rows) {
                if (row.nextTestId() != null && row.nextTestId().equals(test.getId())) {
                    upNext++;
                    // Check if this user has any failed sitting of this test
                    boolean hasFailForThisTest = false;
                    List<TestRegistration> userRegs = testRegistrationRepository.findByUserIdAndCourseIdWithTestDate(row.user().getId(), course.getId());
                    for (TestRegistration tr : userRegs) {
                        if (tr.getTest().getId().equals(test.getId())) {
                            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
                            if (resultOpt.isPresent()) {
                                TestResult r = resultOpt.get();
                                if (r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                                    hasFailForThisTest = true;
                                    break;
                                }
                            }
                        }
                    }
                    if (hasFailForThisTest) retry++;
                }
            }
            summaryByTestId.put(test.getId(), new NextTestSummaryRow(test, upNext, retry));
        }

        return new RunOverviewData(rows, summaryByTestId);
    }

    // =========================================================================
    // Student detail page data
    // =========================================================================

    /** Per-run enrollment info for a student. */
    public record StudentRunInfo(
            Long runId,
            String title,
            LocalDate startDate,
            LocalDate endDate,
            String status,
            int sequence
    ) {}

    /** Per-unit progress row for a student. */
    public record StudentUnitRow(
            int unitNumber,
            String unitTitle,
            boolean finished,
            LocalDateTime finishedAt
    ) {}

    /** Per-registration sitting for a student. */
    public record StudentTestSitting(
            int testNumber,
            String testTitle,
            LocalDate testDate,
            Boolean attended,
            Double percentage,
            Boolean passed,
            String notes
    ) {}

    /** All data needed to render the student detail page. */
    public record StudentDetailData(
            User user,
            String pace,
            int courseRunsCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsPassed,
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean hasUpcomingRegistration,
            String nextTest,
            ParticipantStatus status,
            List<StudentRunInfo> runInfos,
            List<StudentUnitRow> finishedUnits,
            List<StudentUnitRow> inProgressUnits,
            List<StudentTestSitting> testSittings
    ) {}

    public StudentDetailData getStudentDetail(User studentUser, Course course, String pace) {
        LocalDateTime now = LocalDateTime.now(BERLIN);
        LocalDate today = LocalDate.now(BERLIN);

        // --- Unit progress ---
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(studentUser, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int started = 0, completed = 0;
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) completed++;
        }

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();

        // Finished and in-progress unit rows
        List<StudentUnitRow> finishedUnits = new ArrayList<>();
        List<StudentUnitRow> inProgressUnits = new ArrayList<>();
        for (Unit unit : units) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up != null && up.getFinishedAt() != null) {
                finishedUnits.add(new StudentUnitRow(unit.getRunningNumber(), unit.getTitle(), true, up.getFinishedAt()));
            } else if (up != null && up.getStartedAt() != null) {
                inProgressUnits.add(new StudentUnitRow(unit.getRunningNumber(), unit.getTitle(), false, null));
            }
        }

        // --- Cross-run test aggregation ---
        AggregatedTestResults agg = aggregateTestResults(studentUser, course);

        // Next test (first not-yet-passed)
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        String nextTest = "—";
        Test nextTestObj = null;
        for (Test test : tests) {
            boolean passedThis = agg.bestRegistrationByTestId().containsKey(test.getId())
                    && testResultRepository.findByTestRegistration(agg.bestRegistrationByTestId().get(test.getId()))
                            .map(r -> Boolean.TRUE.equals(r.getPassed())).orElse(false);
            if (!passedThis) {
                nextTest = test.getTitle();
                nextTestObj = test;
                break;
            }
        }

        // --- Course runs count ---
        int courseRunsCount = countNonDemoRuns(studentUser, course);

        // --- Run-level statistics ---
        List<TestRegistration> allRegs = testRegistrationRepository.findByUserIdAndCourseIdWithTestDate(studentUser.getId(), course.getId());

        int totalFailures = 0;
        Map<Long, Integer> failCountByTestId = new HashMap<>();
        LocalDate lastAttendedDate = null;
        boolean hasUpcomingReg = false;

        for (TestRegistration tr : allRegs) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult result = resultOpt.get();
                if (result.isAttended()) {
                    if (Boolean.FALSE.equals(result.getPassed())) {
                        totalFailures++;
                        failCountByTestId.merge(tr.getTest().getId(), 1, Integer::sum);
                    }
                    LocalDate td = tr.getTestDate().getScheduledAt().toLocalDate();
                    if (lastAttendedDate == null || td.isAfter(lastAttendedDate)) {
                        lastAttendedDate = td;
                    }
                }
            }
            if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                hasUpcomingReg = true;
            }
        }

        // Open failures
        Integer openFailures = null;
        if (nextTestObj != null) {
            openFailures = failCountByTestId.getOrDefault(nextTestObj.getId(), 0);
        }

        // Days since last attended
        Integer daysSinceLastAttended = null;
        if (lastAttendedDate != null) {
            daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(lastAttendedDate, today);
        }

        // --- Status calculation ---
        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, studentUser);
        int unitsOverdue = 0;
        for (Unit unit : units) {
            UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
            if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, studentUser);
        int testsOverdue = 0;
        for (Test test : tests) {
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

        // --- Course run enrollments ---
        List<StudentRunInfo> runInfos = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseIdWithRun(studentUser, course.getId())) {
            CourseRun run = e.getCourseRun();
            runInfos.add(new StudentRunInfo(run.getId(), run.getTitle(), run.getStartDate(), run.getEndDate(), run.getStatus(), e.getSequence()));
        }

        // --- Test sittings (all registrations, ordered by test date then test number) ---
        List<StudentTestSitting> testSittings = new ArrayList<>();
        // Sort registrations by scheduled date first, then by registration ID for stable order
        allRegs.sort(Comparator
                .comparing((TestRegistration tr) -> tr.getTestDate().getScheduledAt())
                .thenComparing(TestRegistration::getId));

        for (TestRegistration tr : allRegs) {
            Optional<TestResult> resultOpt = testResultRepository.findByTestRegistration(tr);
            if (resultOpt.isPresent()) {
                TestResult result = resultOpt.get();
                testSittings.add(new StudentTestSitting(
                        tr.getTest().getRunningNumber(),
                        tr.getTest().getTitle(),
                        tr.getTestDate().getScheduledAt().toLocalDate(),
                        result.isAttended() ? true : false,
                        result.getPercentage(),
                        result.getPassed(),
                        result.getNotes()
                ));
            } else {
                testSittings.add(new StudentTestSitting(
                        tr.getTest().getRunningNumber(),
                        tr.getTest().getTitle(),
                        tr.getTestDate().getScheduledAt().toLocalDate(),
                        null,  // no result yet
                        null,
                        null,
                        null
                ));
            }
        }

        return new StudentDetailData(
                studentUser, pace, courseRunsCount, started, completed, totalUnits,
                agg.testsRegistered(), agg.testsPassed(), totalFailures, openFailures,
                daysSinceLastAttended, hasUpcomingReg, nextTest, overall,
                runInfos, finishedUnits, inProgressUnits, testSittings
        );
    }
}
