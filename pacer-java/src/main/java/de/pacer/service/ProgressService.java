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

    // Attendance and pass/fail are separate facts (see spec). A test is FAILED only
    // when the student attended and a failing result was recorded; a recorded absence
    // is "not taken" (never registered / overdue); registered-or-attended but ungraded
    // is "awaiting a grade" (REGISTERED) — never failed and never overdue.
    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);
        // Never registered, or recorded absent -> treated as "not taken" (Req 2 & 5).
        if (registration == null || (result != null && !result.isAttended())) {
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Attended with a recorded pass/fail decision (Req 1 & 4).
        if (result != null && result.isAttended()) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        }
        // Registered or attended but no pass/fail recorded yet -> awaiting a grade (Req 3).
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
            int courseRunCount,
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
            // A staff-role user never appears on any overview (Requirement 6).
            if (user.isStaff()) continue;
            String pace = cu.getPace();

            // Number of non-Demo runs the participant is enrolled in (Requirement 5 & 6);
            // reads the same regardless of which run's overview is open.
            int courseRunCount = 0;
            for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunCount++;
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
            // participant is enrolled in (Requirements 2, 3 & 6). A test number counts
            // as passed if any run's result for it is a pass; as failed if a run failed
            // it and none passed. A representative registration/result per test number
            // (preferring a passing one) drives the next-test and overdue logic.
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            Map<Long, TestResult> resultByTestId = new HashMap<>();
            Set<Long> registeredTestIds = new HashSet<>();
            Set<Long> passedTestIds = new HashSet<>();
            Set<Long> failedTestIds = new HashSet<>();
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                registeredTestIds.add(testId);
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                // Pass/fail count only when the student attended and a decision was
                // recorded; an absence or an ungraded result counts as neither (Req 1, 4 & 6).
                boolean thisPassed = result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed());
                boolean thisFailed = result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed());
                if (thisPassed) passedTestIds.add(testId);
                else if (thisFailed) failedTestIds.add(testId);

                TestResult existing = resultByTestId.get(testId);
                boolean existingPassed = existing != null && existing.isAttended() && Boolean.TRUE.equals(existing.getPassed());
                if (!registrationByTestId.containsKey(testId) || (thisPassed && !existingPassed)) {
                    registrationByTestId.put(testId, tr);
                    resultByTestId.put(testId, result);
                }
            }
            failedTestIds.removeAll(passedTestIds);
            int registered = registeredTestIds.size();
            int passed = passedTestIds.size();
            int failed = failedTestIds.size();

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

            rows.add(new ParticipantOverviewRow(user, pace, courseRunCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall));
        }
        return rows;
    }

    // =========================================================================
    // Course-run overview (richer per-student metrics + next-test summary)
    // =========================================================================

    /**
     * A participant's row on the run overview. The base figures (runs, units, tests,
     * status) come from {@link #getInstructorOverview}; the rest are the richer metrics
     * this page adds, each computed over the participant's whole history in the course.
     */
    public record RunOverviewRow(
            User user,
            int courseRunCount,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            int testsRegistered,
            ParticipantStatus status,
            int testFailures,               // total failed sittings across the whole history
            Integer openFailures,           // failed sittings of the next test; null if none
            Integer daysSinceLastAttended,  // whole days since last attended test; null if never
            boolean registeredAhead         // has a registration for a still-future date
    ) {}

    /** One row of the next-test distribution summary — one per course test, in order. */
    public record RunTestSummaryRow(
            int number,
            String title,
            int upNext,              // this run's participants whose next test is this test
            int secondOrLaterTry     // of those, how many have failed this test before
    ) {}


    // =========================================================================
    // Student detail page data structures and method
    // =========================================================================

    /** Information about a course run for the student detail page. */
    public record CourseRunInfo(
            String title,
            String startDateStr,
            String endDateStr,
            String statusLabel,
            int sequence
    ) {}

    /** Unit progress item - either finished or in-progress. */
    public record UnitProgressItem(
            int unitNumber,
            String title,
            boolean finished,
            String finishDateStr  // null if not finished
    ) {}

    /** Test sitting (registration) with optional result. */
    public record TestSitting(
            int testNumber,
            String testTitle,
            String testDateStr,
            Boolean attended,      // true=attended, false=not attended, null=no result yet
            Double percentage,     // null if no result or not attended
            Boolean passed,        // null if no result yet
            String note            // null if none
    ) {}

    /** Complete data for the student detail page. */
    public record StudentDetailData(
            User user,
            String pace,
            int courseRunCount,
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int testsRegistered,
            int testsPassed,
            int testsFailed,
            Integer openFailures,
            Integer daysSinceLastAttended,
            boolean registeredAhead,
            String nextTest,
            ParticipantStatus status,
            List<CourseRunInfo> courseRuns,
            List<UnitProgressItem> finishedUnits,
            List<UnitProgressItem> inProgressUnits,
            List<TestSitting> testSittings
    ) {}

    public StudentDetailData getStudentDetailData(Course course, User user) {
        String pace = "normal";

        // Get CourseUser for pace
        de.pacer.domain.CourseUser cu = null;
        List<de.pacer.domain.CourseUser> participants =
                courseUserRepository.findParticipantsByCourse(course);
        for (de.pacer.domain.CourseUser p : participants) {
            if (p.getUser().getId().equals(user.getId())) {
                cu = p;
                break;
            }
        }
        if (cu != null) pace = cu.getPace();

        LocalDateTime now = LocalDateTime.now();

        // Number of non-Demo runs the participant is enrolled in
        int courseRunCount = 0;
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        for (CourseRunEnrollment e : enrollments) {
            if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunCount++;
        }

        // Unit progress data
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int started = 0, completed = 0;
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) completed++;
        }

        // Build finished units list
        List<UnitProgressItem> finishedUnits = new ArrayList<>();
        for (Unit unit : units) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up != null && up.getFinishedAt() != null) {
                finishedUnits.add(new UnitProgressItem(
                        unit.getRunningNumber(),
                        unit.getTitle(),
                        true,
                        up.getFinishedAt().format(java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy"))
                ));
            }
        }

        // Build in-progress units list (started but not finished)
        List<UnitProgressItem> inProgressUnits = new ArrayList<>();
        for (Unit unit : units) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up != null && up.getStartedAt() != null && up.getFinishedAt() == null) {
                inProgressUnits.add(new UnitProgressItem(
                        unit.getRunningNumber(),
                        unit.getTitle(),
                        false,
                        null
                ));
            }
        }

        // Test data
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);

        // Get all registrations for this user in the course (excluding Demo runs)
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());

        Set<Long> passedTestIds = new HashSet<>();
        Map<Long, Integer> failCountByTestId = new HashMap<>();
        int testsRegistered = 0;
        int testsPassed = 0;
        int testsFailed = 0;
        boolean registeredAhead = false;
        LocalDateTime lastAttended = null;

        // Collect all test registrations by test ID, preferring a passing one for next-test logic
        Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
        Map<Long, TestResult> resultByTestId = new HashMap<>();

        for (TestRegistration tr : registrations) {
            Long testId = tr.getTest().getId();
            LocalDateTime scheduled = tr.getTestDate().getScheduledAt();

            if (scheduled != null && scheduled.isAfter(now)) registeredAhead = true;

            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            boolean attended = result != null && result.isAttended();

            // Track passed/failed for next-test calculation
            if (attended && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(testId);
            } else if (attended && Boolean.FALSE.equals(result.getPassed())) {
                failCountByTestId.merge(testId, 1, Integer::sum);
            }

            // Prefer a passing registration for next-test calculation
            TestResult existing = resultByTestId.get(testId);
            boolean existingPassed = existing != null && existing.isAttended() && Boolean.TRUE.equals(existing.getPassed());
            if (!registrationByTestId.containsKey(testId) || (attended && !existingPassed)) {
                registrationByTestId.put(testId, tr);
                resultByTestId.put(tr.getTest().getId(), result);
            }

            // Track last attended date
            if (attended && scheduled != null
                    && (lastAttended == null || scheduled.isAfter(lastAttended))) {
                lastAttended = scheduled;
            }
        }

        testsRegistered = registrationByTestId.size();

        for (Test test : tests) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            if (reg != null) {
                TestResult result = resultByTestId.get(test.getId());
                boolean attended = result != null && result.isAttended();
                if (attended && Boolean.TRUE.equals(result.getPassed())) {
                    passedTestIds.add(test.getId());
                } else if (attended && Boolean.FALSE.equals(result.getPassed())) {
                    failCountByTestId.merge(test.getId(), 1, Integer::sum);
                }
            }
        }

        // Count passed and failed tests
        for (Long testId : registrationByTestId.keySet()) {
            TestResult result = resultByTestId.get(testId);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                testsPassed++;
            } else if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                testsFailed++;
            }
        }

        // Calculate total failures and open failures
        for (Integer count : failCountByTestId.values()) {
            testsFailed += count;
        }

        // Next test: lowest-numbered test with no recorded passing result
        String nextTest = "—";
        int nextIdx = -1;
        for (int i = 0; i < tests.size(); i++) {
            if (!passedTestIds.contains(tests.get(i).getId())) {
                nextIdx = i;
                nextTest = tests.get(i).getTitle();
                break;
            }
        }

        // Open failures: failed sittings of the next test
        Integer openFailures = null;
        if (nextIdx >= 0) {
            Test nextTestEntity = tests.get(nextIdx);
            openFailures = failCountByTestId.getOrDefault(nextTestEntity.getId(), 0);
        }

        // Days since last attended
        Integer daysSinceLastAttended = lastAttended == null
                ? null
                : (int) ChronoUnit.DAYS.between(lastAttended.toLocalDate(), now.toLocalDate());

        // Participant status calculation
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

        // Build course runs list
        List<CourseRunInfo> courseRuns = new ArrayList<>();
        for (CourseRunEnrollment e : enrollments) {
            CourseRun run = e.getCourseRun();
            courseRuns.add(new CourseRunInfo(
                    run.getTitle(),
                    run.getStartDate().format(java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy")),
                    run.getEndDate().format(java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy")),
                    run.getStatusLabel(),
                    e.getSequence()
            ));
        }

        // Build test sittings list (all registrations with their results)
        List<TestSitting> testSittings = new ArrayList<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);

            Boolean attended = null;
            Double percentage = null;
            Boolean passed = null;
            String note = null;

            if (result != null) {
                attended = result.isAttended();
                percentage = result.getPercentage();
                passed = result.getPassed();
                note = result.getNotes();
            }

            testSittings.add(new TestSitting(
                    tr.getTest().getRunningNumber(),
                    tr.getTest().getTitle(),
                    tr.getTestDate().getScheduledAt().format(java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm")),
                    attended,
                    percentage,
                    passed,
                    note
            ));
        }

        return new StudentDetailData(
                user,
                pace,
                courseRunCount,
                started,
                completed,
                totalUnits,
                testsRegistered,
                testsPassed,
                testsFailed,
                openFailures,
                daysSinceLastAttended,
                registeredAhead,
                nextTest,
                overall,
                courseRuns,
                finishedUnits,
                inProgressUnits,
                testSittings
        );
    }

    public record RunOverviewData(
            List<RunOverviewRow> rows,
            List<RunTestSummaryRow> testSummary
    ) {}

    public RunOverviewData getRunOverview(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<ParticipantOverviewRow> base = getInstructorOverview(course, participants);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        LocalDateTime now = LocalDateTime.now();

        int[] upNext = new int[tests.size()];
        int[] secondTry = new int[tests.size()];

        List<RunOverviewRow> rows = new ArrayList<>();
        for (ParticipantOverviewRow b : base) {
            User user = b.user();

            // Whole history in the course (excluding Demo runs, matching courseRunCount).
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
            Set<Long> passedTestIds = new HashSet<>();
            Map<Long, Integer> failCountByTestId = new HashMap<>();
            int totalFailures = 0;
            boolean registeredAhead = false;
            LocalDateTime lastAttended = null;
            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                LocalDateTime scheduled = tr.getTestDate().getScheduledAt();
                if (scheduled != null && scheduled.isAfter(now)) registeredAhead = true;

                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                boolean attended = result != null && result.isAttended();
                if (attended && Boolean.TRUE.equals(result.getPassed())) {
                    passedTestIds.add(testId);
                } else if (attended && Boolean.FALSE.equals(result.getPassed())) {
                    totalFailures++;
                    failCountByTestId.merge(testId, 1, Integer::sum);
                }
                if (attended && scheduled != null
                        && (lastAttended == null || scheduled.isAfter(lastAttended))) {
                    lastAttended = scheduled;
                }
            }

            // Next test: lowest-numbered test with no recorded passing result; null if all passed.
            int nextIdx = -1;
            for (int i = 0; i < tests.size(); i++) {
                if (!passedTestIds.contains(tests.get(i).getId())) {
                    nextIdx = i;
                    break;
                }
            }

            Integer openFailures = null;
            if (nextIdx >= 0) {
                Test nextTest = tests.get(nextIdx);
                openFailures = failCountByTestId.getOrDefault(nextTest.getId(), 0);
                upNext[nextIdx]++;
                if (openFailures >= 1) secondTry[nextIdx]++;
            }

            Integer daysSinceLastAttended = lastAttended == null
                    ? null
                    : (int) ChronoUnit.DAYS.between(lastAttended.toLocalDate(), now.toLocalDate());

            rows.add(new RunOverviewRow(user, b.courseRunCount(), b.unitsCompleted(), b.totalUnits(),
                    b.testsPassed(), b.testsRegistered(), b.status(),
                    totalFailures, openFailures, daysSinceLastAttended, registeredAhead));
        }

        List<RunTestSummaryRow> summary = new ArrayList<>();
        for (int i = 0; i < tests.size(); i++) {
            Test t = tests.get(i);
            summary.add(new RunTestSummaryRow(t.getRunningNumber(), t.getTitle(), upNext[i], secondTry[i]));
        }
        return new RunOverviewData(rows, summary);
    }
}
