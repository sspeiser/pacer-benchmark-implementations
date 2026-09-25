package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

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
            // Never registered: not yet due or overdue
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // Student is registered for the test

        if (result != null) {
            if (!result.isAttended()) {
                // Absent — treated as "not taken". Attendance is authoritative:
                // never reported as failed regardless of any stray pass/fail value.
                boolean overdue = dueDate != null && now.isAfter(dueDate);
                return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
            }

            // Student attended — check pass/fail result
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;

            // Attended but no pass/fail recorded — awaiting a grade, never overdue
            return TestStatus.REGISTERED;
        }

        // Registered but no result recorded yet — awaiting a grade, never overdue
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
            ParticipantStatus status
    ) {}

    /** Run-scoped participant row with extra fields (totalTestFailures, openFailures, etc.). */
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
            int totalTestFailures,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean hasFutureRegistration,
            ParticipantStatus status,
            long courseRunCount
    ) {}

    /** Summary row for the next-test table on the run overview. */
    public record NextTestSummaryRow(
            de.pacer.domain.Test test,
            int upNext,
            int secondOrLaterTry
    ) {}

    /**
     * Returns participant overview rows scoped to a single course run.
     * Only participants enrolled in this run are listed; their progress figures
     * are computed across the whole course (enrollment-in-a-run does not change
     * how progress is calculated).
     *
     * Staff-role users and demo-run enrollments are excluded from the results.
     */
    @Transactional(readOnly = true)
    public List<RunParticipantOverviewRow> getRunParticipantOverview(Course course, CourseRun run) {
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);

        // Filter out staff users — they never appear on any overview.
        List<CourseRunEnrollment> filteredEnrollments = enrollments.stream()
                .filter(e -> !e.getUser().isStaff())
                .toList();

        // Gather the CourseUser records for these enrolled users so we can read their pace.
        List<de.pacer.domain.CourseUser> participants = new ArrayList<>();
        Set<Long> seenUserIds = new HashSet<>();
        for (CourseRunEnrollment cre : filteredEnrollments) {
            if (seenUserIds.add(cre.getUser().getId())) {
                courseUserRepositorySvc.findByUserAndCourse(cre.getUser(), course).ifPresent(participants::add);
            }
        }

        // Pre-fetch units and tests for next-unit/next-test lookup.
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        List<RunParticipantOverviewRow> result = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            String pace = cu.getPace();

            // Unit progress (already cross-run — units are course-level, not run-level).
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int started = 0, completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getStartedAt() != null) started++;
                if (up.getFinishedAt() != null) completed++;
            }

            int goalsAchieved = learningGoalProgressRepository.findByUserAndCourseId(user, course.getId()).size();
            int totalGoals = 0;
            for (Unit unit : units) {
                totalGoals += learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
            }

            // Test results aggregated across all non-demo runs by test ID (running number).
            // A test counts as passed if the user has at least one passing result for it.
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new LinkedHashMap<>();
            Set<Long> passedTestIds = new HashSet<>();
            // totalTestFailures counts every attended+failed sitting (not distinct tests).
            int totalTestFailures = 0;
            // Track failed sittings per test ID for open-failures computation.
            Map<Long, Integer> failuresByTestId = new HashMap<>();
            // Most recent attended test date.
            LocalDateTime lastAttendedAt = null;
            // Whether any registration is for a future date.
            boolean hasFutureRegistration = false;
            LocalDate today = LocalDate.now();
            for (TestRegistration tr : registrations) {
                registrationByTestId.putIfAbsent(tr.getTest().getId(), tr);
                Optional<TestResult> result2 = testResultRepository.findByTestRegistration(tr);
                if (result2.isPresent()) {
                    TestResult res = result2.get();
                    if (res.isAttended() && Boolean.TRUE.equals(res.getPassed())) {
                        passedTestIds.add(tr.getTest().getId());
                    } else if (res.isAttended() && Boolean.FALSE.equals(res.getPassed())) {
                        totalTestFailures++;
                        failuresByTestId.merge(tr.getTest().getId(), 1, Integer::sum);
                    }
                    // Track most recent attended test (attended = they showed up).
                    if (res.isAttended() && res.getRecordedAt() != null) {
                        if (lastAttendedAt == null || res.getRecordedAt().isAfter(lastAttendedAt)) {
                            lastAttendedAt = res.getRecordedAt();
                        }
                    }
                }
                // Check for future registration date.
                if (tr.getTestDate() != null && tr.getTestDate().getScheduledAt() != null) {
                    if (tr.getTestDate().getScheduledAt().toLocalDate().isAfter(today)) {
                        hasFutureRegistration = true;
                    }
                }
            }

            // "testsFailed" — distinct tests whose latest attempt is a fail and no pass — kept for
            // course-wide instructor overview compatibility.
            Set<Long> failedTestIds = new HashSet<>();
            for (Long testId : failuresByTestId.keySet()) {
                if (!passedTestIds.contains(testId)) failedTestIds.add(testId);
            }
            int testsFailed = failedTestIds.size();

            int testsRegistered = registrationByTestId.size();
            int testsPassed = passedTestIds.size();

            // Schedule-based overdue calculations use all enrollments (including demo).
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            LocalDateTime now = LocalDateTime.now();
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdueCount = 0;
            for (Test test : tests) {
                TestRegistration reg = registrationByTestId.get(test.getId());
                TestResult result2 = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
                TestStatus status = calculateTestStatus(reg, result2, testSchedule.get(test.getId()), now);
                if (status == TestStatus.OVERDUE || status == TestStatus.FAILED) testsOverdueCount++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdueCount >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdueCount >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            // Next test: first test (by runningNumber) that has not been passed.
            // Used internally for open-failures computation and next-test summary — no longer shown as column.
            Long nextTestId = null;
            for (Test test : tests) {
                boolean passed = passedTestIds.contains(test.getId());
                if (!passed) {
                    nextTestId = test.getId();
                    break;
                }
            }

            // Open failures: failed sittings of the participant's next test.
            Integer openFailures = null;
            if (nextTestId != null) {
                openFailures = failuresByTestId.getOrDefault(nextTestId, 0);
            }

            // Days since last attended test (whole days).
            Integer daysSinceLastAttended = null;
            if (lastAttendedAt != null) {
                daysSinceLastAttended = (int) ChronoUnit.DAYS.between(
                        lastAttendedAt.toLocalDate(), today);
            }

            // Course run count: number of non-demo runs this participant is enrolled in.
            long courseRunCount = courseRunEnrollmentRepository.countNonDemoRunsForUserAndCourse(user, course.getId());

            result.add(new RunParticipantOverviewRow(
                    user, pace, started, completed, units.size(),
                    goalsAchieved, totalGoals,
                    testsRegistered, testsPassed, testsFailed,
                    totalTestFailures, openFailures, daysSinceLastAttended, hasFutureRegistration,
                    overall,
                    courseRunCount
            ));
        }
        return result;
    }

    /**
     * Returns a next-test summary for the run overview page.
     * For each course test, counts how many of this run's participants have that test as their
     * "next test" (up next), and of those, how many have at least one failed sitting (2nd+ try).
     * Staff users are excluded.
     */
    @Transactional(readOnly = true)
    public List<NextTestSummaryRow> getNextTestSummary(Course course, CourseRun run) {
        // Get this run's participants — findByCourseRunWithUser eagerly loads User.
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        List<User> participantUsers = new ArrayList<>();
        Set<Long> seenUserIds = new HashSet<>();
        for (CourseRunEnrollment cre : enrollments) {
            if (!cre.getUser().isStaff() && seenUserIds.add(cre.getUser().getId())) {
                participantUsers.add(cre.getUser());
            }
        }

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // For each participant, determine their next test and whether they have any failed sitting of it.
        Map<Long, Integer> upNextByTestId = new HashMap<>();
        Map<Long, Integer> secondOrLaterByTestId = new HashMap<>();

        for (User user : participantUsers) {
            // Find their passed test IDs and failed test IDs.
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Set<Long> passedTestIds = new HashSet<>();
            Set<Long> failedTestIds = new HashSet<>();
            for (TestRegistration tr : registrations) {
                Optional<TestResult> result2 = testResultRepository.findByTestRegistration(tr);
                if (result2.isPresent()) {
                    if (result2.get().isAttended() && Boolean.TRUE.equals(result2.get().getPassed())) {
                        passedTestIds.add(tr.getTest().getId());
                    } else if (result2.get().isAttended() && Boolean.FALSE.equals(result2.get().getPassed())) {
                        failedTestIds.add(tr.getTest().getId());
                    }
                }
            }

            // Next test: first test by running number that has not been passed.
            Long nextTestId = null;
            for (Test test : tests) {
                if (!passedTestIds.contains(test.getId())) {
                    nextTestId = test.getId();
                    break;
                }
            }

            if (nextTestId != null) {
                upNextByTestId.merge(nextTestId, 1, Integer::sum);
                if (failedTestIds.contains(nextTestId)) {
                    secondOrLaterByTestId.merge(nextTestId, 1, Integer::sum);
                }
            }
        }

        // Build one row per test.
        List<NextTestSummaryRow> rows = new ArrayList<>();
        for (Test test : tests) {
            rows.add(new NextTestSummaryRow(
                    test,
                    upNextByTestId.getOrDefault(test.getId(), 0),
                    secondOrLaterByTestId.getOrDefault(test.getId(), 0)
            ));
        }
        return rows;
    }

    /**
     * Returns the lowest-numbered test in the course for which the participant has
     * no recorded passing result. A passing result requires attendance and a graded
     * pass (passed == true). If every test has been passed, returns null.
     */
    public Test findNextNotYetPassedTest(Course course, User user) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test test : tests) {
            // Check all non-demo registrations for this user/test to see if any passed.
            boolean passed = false;
            List<TestRegistration> regs = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
            for (TestRegistration reg : regs) {
                if (reg.getTest().getId().equals(test.getId())) {
                    Optional<TestResult> result = testResultRepository.findByTestRegistration(reg);
                    if (result.isPresent() && result.get().isAttended()
                            && Boolean.TRUE.equals(result.get().getPassed())) {
                        passed = true;
                        break;
                    }
                }
            }
            if (!passed) return test;
        }
        return null;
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

            // Staff users never appear on any overview.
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

            // Test results aggregated across all non-demo runs by test ID (running number).
            // A test counts as passed if the user has at least one passing result for it.
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            Set<Long> passedTestIds = new HashSet<>();
            Set<Long> failedTestIds = new HashSet<>();
            for (TestRegistration tr : registrations) {
                registrationByTestId.putIfAbsent(tr.getTest().getId(), tr);
                Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                if (result.isPresent()) {
                    if (Boolean.TRUE.equals(result.get().getPassed())) {
                        passedTestIds.add(tr.getTest().getId());
                    } else if (result.get().isAttended() && Boolean.FALSE.equals(result.get().getPassed())) {
                        failedTestIds.add(tr.getTest().getId());
                    }
                }
            }

            // A test is "failed" only if attended-and-graded-as-fail and no pass result for it.
            int failed = 0;
            for (Long testId : failedTestIds) {
                if (!passedTestIds.contains(testId)) failed++;
            }

            int registered = registrationByTestId.size();
            int passed = passedTestIds.size();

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
                    goalsAchieved, totalGoals, registered, passed, failed, overall));
        }
        return rows;
    }
}
