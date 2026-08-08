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
        NOT_YET_DUE, PENDING_GRADE, PASSED, FAILED, OVERDUE;

        public String cssClass() {
            return switch (this) {
                case NOT_YET_DUE -> "grey";
                case PENDING_GRADE -> "pending";
                case PASSED -> "passed";
                case FAILED, OVERDUE -> "red";
            };
        }

        public String label() {
            return switch (this) {
                case NOT_YET_DUE -> "Not yet due";
                case PENDING_GRADE -> "Registered";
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

        // No registration → never-registered behavior: NOT_YET_DUE before due, OVERDUE after
        if (registration == null) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_YET_DUE;
        }

        // Registration exists but no result at all → pending grade (never overdue, never failed)
        if (result == null) {
            return TestStatus.PENDING_GRADE;
        }

        // Result exists — attendance is authoritative (Requirement 2)
        if (!result.isAttended()) {
            // Absent treated as "not taken": NOT_YET_DUE before due, OVERDUE after. Never failed.
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_YET_DUE;
        }

        // Attended + pass/fail recorded
        if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
        if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;

        // Attended but no pass/fail decided → pending grade (even with a score, Requirement 3)
        return TestStatus.PENDING_GRADE;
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

    /** Run-scoped participant overview row — per-student metrics for the run overview page. */
    public record RunParticipantOverviewRow(
            User user,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsCompleted,
            int totalFailedSittings,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean hasUpcomingRegistration,
            ParticipantStatus status,
            int courseRuns
    ) {}

    /** One row of the next-test summary table (one per course test). */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLaterTry
    ) {}

    /** Returns run-scoped overview rows for the participants enrolled in the given course run. */
    public List<RunParticipantOverviewRow> getRunOverview(de.pacer.domain.Course course,
                                                           de.pacer.domain.CourseRun run,
                                                           List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now(BERLIN);

        List<RunParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();

            // Filter out staff users
            if (user.isStaff()) continue;

            String pace = cu.getPace();

            // Count non-demo runs this user is enrolled in
            int courseRunsCount = (int) courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(user, course.getId());

            // --- Unit progress (global across runs) ---
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            // --- Test data: ALL registrations across the whole course history ---
            List<TestRegistration> allRegistrations =
                    testRegistrationRepository.findByUserAndCourseId(user, course.getId());

            // Best registration per test (for existing columns: testsRegistered, testsCompleted)
            Map<Long, TestRegistration> bestByTestId = new LinkedHashMap<>();
            for (TestRegistration tr : allRegistrations) {
                Long testId = tr.getTest().getId();
                if (!bestByTestId.containsKey(testId)) {
                    bestByTestId.put(testId, tr);
                } else {
                    TestRegistration existing = bestByTestId.get(testId);
                    Optional<TestResult> existingResult = testResultRepository.findByTestRegistration(existing);
                    Optional<TestResult> thisResult = testResultRepository.findByTestRegistration(tr);
                    if (existingResult.isEmpty() && thisResult.isPresent()) {
                        bestByTestId.put(testId, tr);
                    } else if (existingResult.isPresent() && thisResult.isPresent()) {
                        if (Boolean.FALSE.equals(existingResult.get().getPassed()) &&
                            Boolean.TRUE.equals(thisResult.get().getPassed())) {
                            bestByTestId.put(testId, tr);
                        }
                    }
                }
            }

            int registered = bestByTestId.size();
            int testCompleted = 0;
            for (TestRegistration tr : bestByTestId.values()) {
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) testCompleted++;
            }

            // --- Total failed sittings: count across ALL registrations ---
            int totalFailedSittings = 0;
            for (TestRegistration tr : allRegistrations) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                    totalFailedSittings++;
                }
            }

            // --- Passed tests set (for determining next test) ---
            List<Test> passedTests = testResultRepository.findPassedTests(user, course.getId());
            Set<Integer> passedRunningNumbers = passedTests.stream()
                    .map(Test::getRunningNumber).collect(java.util.stream.Collectors.toSet());

            // Next test: lowest-numbered test with no recorded passing result
            Test nextTestObj = null;
            for (Test test : tests) {
                if (!passedRunningNumbers.contains(test.getRunningNumber())) {
                    nextTestObj = test;
                    break;
                }
            }

            // --- Open failures: failed sittings of the next test ---
            Integer openFailures = null;  // null = no next test (passed everything)
            if (nextTestObj != null) {
                int openFailureCount = 0;
                for (TestRegistration tr : allRegistrations) {
                    if (tr.getTest().getId().equals(nextTestObj.getId())) {
                        TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                        if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                            openFailureCount++;
                        }
                    }
                }
                openFailures = openFailureCount;
            }

            // --- Days since last attended test ---
            Integer daysSinceLastAttended = null;  // null = never attended a test
            LocalDate latestAttendedDate = null;
            for (TestRegistration tr : allRegistrations) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (result != null && result.isAttended()) {
                    LocalDate testDateLocal = tr.getTestDate().getScheduledAt().toLocalDate();
                    if (latestAttendedDate == null || testDateLocal.isAfter(latestAttendedDate)) {
                        latestAttendedDate = testDateLocal;
                    }
                }
            }
            if (latestAttendedDate != null) {
                daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(latestAttendedDate, now.toLocalDate());
            }

            // --- Registered ahead: any registration for a future date ---
            boolean hasUpcomingRegistration = false;
            for (TestRegistration tr : allRegistrations) {
                if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                    hasUpcomingRegistration = true;
                    break;
                }
            }

            // --- Status computation (unchanged) ---
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                TestRegistration reg = bestByTestId.get(test.getId());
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

            rows.add(new RunParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    registered, testCompleted, totalFailedSittings, openFailures, daysSinceLastAttended,
                    hasUpcomingRegistration, overall, courseRunsCount));
        }
        return rows;
    }

    /** Builds the next-test summary for a course run's participants. */
    public List<NextTestSummaryRow> getRunNextTestSummary(de.pacer.domain.Course course,
                                                           List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // upNext / secondOrLaterTry counters per test (by test id)
        Map<Long, int[]> countsByTestId = new LinkedHashMap<>();
        for (Test test : tests) {
            countsByTestId.put(test.getId(), new int[]{0, 0});
        }

        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;

            // Determine next test (same logic as in getRunOverview)
            List<Test> passedTests = testResultRepository.findPassedTests(user, course.getId());
            Set<Integer> passedRunningNumbers = passedTests.stream()
                    .map(Test::getRunningNumber).collect(java.util.stream.Collectors.toSet());

            Test nextTestObj = null;
            for (Test test : tests) {
                if (!passedRunningNumbers.contains(test.getRunningNumber())) {
                    nextTestObj = test;
                    break;
                }
            }
            if (nextTestObj == null) continue;  // passed everything

            // Increment up-next count
            countsByTestId.get(nextTestObj.getId())[0]++;

            // Check if they have at least one failed sitting of this test
            List<TestRegistration> allRegistrations =
                    testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            boolean hasFailureOfNextTest = false;
            for (TestRegistration tr : allRegistrations) {
                if (tr.getTest().getId().equals(nextTestObj.getId())) {
                    TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                        hasFailureOfNextTest = true;
                        break;
                    }
                }
            }
            if (hasFailureOfNextTest) {
                countsByTestId.get(nextTestObj.getId())[1]++;
            }
        }

        List<NextTestSummaryRow> summaryRows = new ArrayList<>();
        for (Test test : tests) {
            int[] counts = countsByTestId.get(test.getId());
            summaryRows.add(new NextTestSummaryRow(test, counts[0], counts[1]));
        }
        return summaryRows;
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

    // =========================================================================
    // Student detail page data
    // =========================================================================

    public record StudentDetailStats(
            int courseRuns,
            String pace,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsCompleted,
            int totalFailedSittings,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean hasUpcomingRegistration,
            ParticipantStatus status,
            Test nextTest
    ) {}

    public record StudentRun(
            Long runId,
            String title,
            java.time.LocalDate startDate,
            java.time.LocalDate endDate,
            String status,
            int sequence
    ) {}

    public record UnitProgressRow(
            int unitNumber,
            String unitTitle,
            boolean finished,
            java.time.LocalDateTime finishedAt
    ) {}

    public record TestHistoryRow(
            int testNumber,
            String testTitle,
            java.time.LocalDateTime testDate,
            Boolean attended,
            Double percentage,
            Boolean passed,
            String notes,
            boolean awaitingResult
    ) {}

    /** Gathers all data for the student detail page. */
    public StudentDetailStats getStudentDetailStats(de.pacer.domain.Course course,
                                                     de.pacer.domain.CourseUser cu) {
        User user = cu.getUser();
        String pace = cu.getPace();

        // Non-demo run count
        int courseRunsCount = (int) courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(user, course.getId());

        // Unit progress
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();

        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int started = 0, completed = 0;
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) completed++;
        }

        // All registrations
        List<TestRegistration> allRegistrations =
                testRegistrationRepository.findByUserAndCourseId(user, course.getId());

        // Best registration per test
        Map<Long, TestRegistration> bestByTestId = new LinkedHashMap<>();
        for (TestRegistration tr : allRegistrations) {
            Long testId = tr.getTest().getId();
            if (!bestByTestId.containsKey(testId)) {
                bestByTestId.put(testId, tr);
            } else {
                TestRegistration existing = bestByTestId.get(testId);
                Optional<TestResult> existingResult = testResultRepository.findByTestRegistration(existing);
                Optional<TestResult> thisResult = testResultRepository.findByTestRegistration(tr);
                if (existingResult.isEmpty() && thisResult.isPresent()) {
                    bestByTestId.put(testId, tr);
                } else if (existingResult.isPresent() && thisResult.isPresent()) {
                    if (Boolean.FALSE.equals(existingResult.get().getPassed()) &&
                        Boolean.TRUE.equals(thisResult.get().getPassed())) {
                        bestByTestId.put(testId, tr);
                    }
                }
            }
        }

        int registered = bestByTestId.size();
        int testCompleted = 0;
        for (TestRegistration tr : bestByTestId.values()) {
            Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
            if (result.isPresent()) testCompleted++;
        }

        // Total failed sittings
        int totalFailedSittings = 0;
        for (TestRegistration tr : allRegistrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                totalFailedSittings++;
            }
        }

        // Passed tests → next test
        List<Test> passedTests = testResultRepository.findPassedTests(user, course.getId());
        Set<Integer> passedRunningNumbers = passedTests.stream()
                .map(Test::getRunningNumber).collect(java.util.stream.Collectors.toSet());

        Test nextTestObj = null;
        for (Test test : tests) {
            if (!passedRunningNumbers.contains(test.getRunningNumber())) {
                nextTestObj = test;
                break;
            }
        }

        // Open failures
        Integer openFailures = null;
        if (nextTestObj != null) {
            int openFailureCount = 0;
            for (TestRegistration tr : allRegistrations) {
                if (tr.getTest().getId().equals(nextTestObj.getId())) {
                    TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                        openFailureCount++;
                    }
                }
            }
            openFailures = openFailureCount;
        }

        // Days since last attended
        LocalDateTime now = LocalDateTime.now(BERLIN);
        Integer daysSinceLastAttended = null;
        LocalDate latestAttendedDate = null;
        for (TestRegistration tr : allRegistrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended()) {
                LocalDate testDateLocal = tr.getTestDate().getScheduledAt().toLocalDate();
                if (latestAttendedDate == null || testDateLocal.isAfter(latestAttendedDate)) {
                    latestAttendedDate = testDateLocal;
                }
            }
        }
        if (latestAttendedDate != null) {
            daysSinceLastAttended = (int) java.time.temporal.ChronoUnit.DAYS.between(latestAttendedDate, now.toLocalDate());
        }

        // Registered ahead
        boolean hasUpcomingRegistration = false;
        for (TestRegistration tr : allRegistrations) {
            if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                hasUpcomingRegistration = true;
                break;
            }
        }

        // Status computation
        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
        int unitsOverdue = 0;
        for (Unit unit : units) {
            UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
            if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
        int testsOverdue = 0;
        for (Test test : tests) {
            TestRegistration reg = bestByTestId.get(test.getId());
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

        return new StudentDetailStats(courseRunsCount, pace, started, completed, totalUnits,
                registered, testCompleted, totalFailedSittings, openFailures, daysSinceLastAttended,
                hasUpcomingRegistration, overall, nextTestObj);
    }

    /** Returns the course runs this student is enrolled in (non-demo). */
    public List<StudentRun> getStudentRuns(User user, de.pacer.domain.Course course) {
        List<CourseRunEnrollment> enrollments =
                courseRunEnrollmentRepository.findByUserAndCourseIdWithRuns(user, course.getId());

        List<StudentRun> runs = new ArrayList<>();
        for (CourseRunEnrollment e : enrollments) {
            CourseRun run = e.getCourseRun();
            if ("demo".equals(run.getStatus())) continue;
            runs.add(new StudentRun(run.getId(), run.getTitle(), run.getStartDate(), run.getEndDate(),
                    run.getStatus(), e.getSequence()));
        }
        runs.sort(Comparator.comparing(StudentRun::sequence));
        return runs;
    }

    /** Returns unit progress rows: finished and in-progress units. */
    public List<UnitProgressRow> getStudentUnitProgress(User user, de.pacer.domain.Course course) {
        List<Unit> allUnits = unitRepository.findByCourseOrderByRunningNumber(course);
        List<UnitProgress> progresses =
                unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());

        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : progresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }

        List<UnitProgressRow> rows = new ArrayList<>();
        for (Unit unit : allUnits) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up == null) continue;
            boolean finished = up.getFinishedAt() != null;
            boolean started = up.getStartedAt() != null;
            if (!started) continue;
            rows.add(new UnitProgressRow(unit.getRunningNumber(), unit.getTitle(),
                    finished, up.getFinishedAt()));
        }
        return rows;
    }

    /** Returns all test registrations for this student, ordered by test date. */
    public List<TestHistoryRow> getStudentTestHistory(User user, de.pacer.domain.Course course) {
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseId(user, course.getId());

        List<TestHistoryRow> rows = new ArrayList<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            boolean awaiting = (result == null);
            rows.add(new TestHistoryRow(
                    tr.getTest().getRunningNumber(),
                    tr.getTest().getTitle(),
                    tr.getTestDate().getScheduledAt(),
                    result != null ? result.isAttended() : null,
                    result != null ? result.getPercentage() : null,
                    result != null ? result.getPassed() : null,
                    result != null ? result.getNotes() : null,
                    awaiting
            ));
        }
        rows.sort(Comparator.comparing(TestHistoryRow::testDate));
        return rows;
    }
}
