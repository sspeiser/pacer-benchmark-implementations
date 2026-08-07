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
            final TestResultRepository testResultRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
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
                           TestDateRepository testDateRepository,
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
        this.testDateRepository = testDateRepository;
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

    public boolean hasPassedAnyTest(Course course, String pace, User user) {
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                return true;
            }
        }
        return false;
    }

    /**
     * Returns the next not-yet-passed test for the given user in the course —
     * i.e. the lowest-numbered test for which the user has no attended+passed result.
     * Returns null if the user has passed every test (or has no tests at all).
     */
    public Test getNextNotYetPassedTest(Course course, User user) {
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(tr.getTest().getId());
            }
        }
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) {
                return test;
            }
        }
        return null;   // every test passed
    }

    public List<Test> findByCourseOrderByRunningNumber(Course course) {
        return testRepository.findByCourseOrderByRunningNumber(course);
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
        // No registration at all: not yet due until the test date passes.
        if (registration == null) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Student has registered for this test but never attended.
        // Attendance is authoritative: an absence means the test was not taken.
        if (result != null && !result.isAttended()) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.PENDING_GRADE;
        }
        // Student has attended the test or we have a result that implies attendance.
        if (result != null) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
            // Score recorded but no pass/fail decision yet — awaiting grade.
            return TestStatus.PENDING_GRADE;
        }
        // No result recorded at all: student registered, awaiting grading.
        // Return REGISTERED to indicate the registration state (agnostic of timing per spec).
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

    public record RunOverviewRow(
            User user,
            String pace,
            int courseRunCount,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            int testsRegistered,
            int testFailures,         // Requirement 1: total failed sittings
            int openFailures,         // Requirement 2: failed sittings of next test (−1 for "no next test")
            long daysSinceLastAttended, // Requirement 3: whole days since last attended (−1 if never)
            boolean registeredAhead,  // Requirement 4: has future registration
            String statusLabel,
            String statusCssClass,
            String nextUnit,
            String nextTest           // kept for internal use, not displayed
    ) {}

    /** Container holding both the per-participant rows AND the next-test summary. */
    public record CourseRunOverviewResult(
            List<RunOverviewRow> rows,
            int[] upNextByTestId,
            int[] secondPlusTryByTestId
    ) {}

    // ==========================================================================
    // Student detail page
    // ==========================================================================

    /** Headline statistics for a student across all their course runs. */
    public record StudentStats(
            int courseRunCount,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            int testsRegistered,
            int testFailures,
            int openFailures,       // -1 when no next test
            long daysSinceLastAttended,  // -1 when never attended
            boolean registeredAhead,
            String nextTest,
            String statusLabel,
            String statusCssClass
    ) {}

    /**
     * Computes all data needed for a student's detail page across their whole history in the course.
     */
    public StudentDetailData getStudentDetailData(Course course, User user, CourseRun run) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        // --- Enrollments for this student in the course ---
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        // Sort by sequence to present in enrollment order
        enrollments.sort(Comparator.comparingInt(CourseRunEnrollment::getSequence));

        // Count non-Demo runs for the "course runs" statistic.
        int courseRunCount = 0;
        for (CourseRunEnrollment e : enrollments) {
            if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunCount++;
        }

        // String version of pace from course_user or default to "normal"
        de.pacer.domain.CourseUser courseUser = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        String studentPace = courseUser != null ? courseUser.getPace() : "normal";

        // --- Unit progress ---
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        int completed = 0;
        for (UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
            if (up.getFinishedAt() != null) completed++;
        }

        // --- Test registrations and results across whole history ---
        List<TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());

        Set<Long> passedTestIds = new HashSet<>();
        int totalTestFailures = 0;
        long lastAttendedDate = -1;
        boolean anyFutureReg = false;

        for (TestRegistration tr : registrations) {
            Long testId = tr.getTest().getId();
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);

            // Passed check.
            boolean thisPassed = result != null && Boolean.TRUE.equals(result.getPassed());
            if (thisPassed) passedTestIds.add(testId);

            // Count failed sittings (attended AND graded as fail specifically).
            if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                totalTestFailures++;
            }

            // Track last attended date.
            if (result != null && result.isAttended()) {
                LocalDate attDate = result.getRecordedAt().toLocalDate();
                long epochDay = attDate.toEpochDay();
                if (lastAttendedDate == -1 || epochDay > lastAttendedDate) {
                    lastAttendedDate = epochDay;
                }
            }

            // Future registration check.
            TestDate td = tr.getTestDate();
            if (td != null && td.getScheduledAt() != null
                    && td.getScheduledAt().isAfter(LocalDateTime.now())) {
                anyFutureReg = true;
            }
        }

        // Next test: first not-yet-passed test by running number.
        String nextTestStr = "—";
        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) {
                nextTestStr = test.getTitle();
                break;
            }
        }

        // Open failures: failed sittings of the next test.
        int openFailures = -1; // sentinel "no number"
        for (TestRegistration tr : registrations) {
            if (nextTestStr.equals("—")) break;
            // Find the test whose title matches our nextTestStr
            for (Test test : tests) {
                if (test.getTitle().equals(nextTestStr)) {
                    if (tr.getTest().getId().equals(test.getId())) {
                        TestResult res = testResultRepository.findByTestRegistration(tr).orElse(null);
                        if (res != null && res.isAttended() && Boolean.FALSE.equals(res.getPassed())) {
                            openFailures++;
                        }
                    }
                    break;
                }
            }
        }

        // Days since last attended.
        long daysSince = -1;
        if (lastAttendedDate != -1) {
            daysSince = LocalDate.now().toEpochDay() - lastAttendedDate;
        }

        // Status calculation (same as run overview).
        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, studentPace, user);
        int unitsOverdue = 0;
        for (Unit unit : units) {
            UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()),
                    unitSchedule.get(unit.getId()), now);
            if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, studentPace, user);
        int testsOverdue = 0;
        for (Test test : tests) {
            TestRegistration reg = registrations.stream()
                    .filter(tr -> tr.getTest().getId().equals(test.getId()))
                    .findFirst().orElse(null);
            TestResult result = reg != null ? testResultRepository.findByTestRegistration(reg).orElse(null)
                    : null;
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

        // Tests registered: distinct test IDs from registrations.
        int testsRegistered = registrations.stream().map(tr -> tr.getTest()).distinct().collect(java.util.stream.Collectors.toSet()).size();
        int testsPassed = passedTestIds.size();

        StudentStats stats = new StudentStats(
                courseRunCount,
                completed,
                totalUnits,
                testsPassed,
                testsRegistered,
                totalTestFailures,
                openFailures,
                daysSince,
                anyFutureReg,
                nextTestStr,
                overall.label(),
                overall.cssClass()
        );

        // Build test sitting list (sorted by test date, then test number).
        registrations.sort(Comparator.comparing(
                (TestRegistration tr) -> tr.getTestDate() != null ? tr.getTestDate().getScheduledAt() : LocalDateTime.MIN)
                .thenComparing(tr -> tr.getTest().getRunningNumber()));

        Map<Long, UnitProgress> finishedMap = new HashMap<>();
        Map<Long, UnitProgress> startedButNotFinishedMap = new HashMap<>();
        for (UnitProgress up : unitProgresses) {
            if (up.getFinishedAt() != null) {
                finishedMap.put(up.getUnit().getId(), up);
            } else if (up.getStartedAt() != null) {
                startedButNotFinishedMap.put(up.getUnit().getId(), up);
            }
        }

        List<TestSitting> testSittings = new ArrayList<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            LocalDateTime scheduledAt = tr.getTestDate() != null ? tr.getTestDate().getScheduledAt() : null;
            boolean hasResult = result != null;
            testSittings.add(new TestSitting(
                    tr.getTest(),
                    tr,
                    scheduledAt,
                    hasResult ? result.getPassed() : null,
                    hasResult ? result.getPercentage() : null,
                    hasResult ? (result.isAttended() ? Boolean.TRUE : Boolean.FALSE) : null,
                    hasResult,
                    hasResult ? result.getNotes() : null));
        }

        StudentDetailData data = new StudentDetailData(
                stats,
                enrollments,
                units,
                finishedMap,
                startedButNotFinishedMap,
                testSittings,
                studentPace);
        return data;
    }

    /** One registration plus its data, unified for Thymeleaf access. */
    public record TestSitting(
            de.pacer.domain.Test test,
            de.pacer.domain.TestRegistration registration,
            java.time.LocalDateTime teScheduledAt,
            Boolean passed,
            Double percentage,
            Boolean attended,
            boolean hasResult,
            String notes
    ) {
        public boolean awaiting() { return !hasResult; }
    }

    /** Container for student detail page data. */
    public record StudentDetailData(
            StudentStats stats,
            List<CourseRunEnrollment> enrollments,
            List<de.pacer.domain.Unit> allUnits,
            Map<Long, UnitProgress> unitFinishedMap,
            Map<Long, UnitProgress> unitStartedButNotFinishedMap,
            List<TestSitting> testSittings,
            String studentPace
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
            // as passed if any run's result for it is a pass; as failed only when
            // the student attended and was graded as failing — provided no run passed it.
            // A representative registration/result per test number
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
                boolean thisPassed = result != null && Boolean.TRUE.equals(result.getPassed());
                if (thisPassed) passedTestIds.add(testId);

                // Per-requirement 1: failed only when student attended AND graded as fail.
                boolean attended = result != null && result.isAttended();
                boolean thisFailed = attended && Boolean.FALSE.equals(result.getPassed());
                if (thisFailed) failedTestIds.add(testId);

                TestResult existing = resultByTestId.get(testId);
                boolean existingPassed = existing != null && Boolean.TRUE.equals(existing.getPassed());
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
    // Per-course-run overview with richer per-student metrics
    // =========================================================================

    /**
     * Returns per-participant rows for a single course run's management page.
     * Each row is computed over the participant's whole history in the course
     * (all their non-Demo runs), consistent with the "courses runs" column already shown.
     */
    public CourseRunOverviewResult getCourseRunOverview(Course course, CourseRun run,
                                                     List<CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();
        LocalDateTime now = LocalDateTime.now();

        // Collect all enrollments for this run to check upcoming registrations.
        Set<Long> runTestDateIds = new HashSet<>();
        for (TestDate td : testDateRepository.findByCourseRunOrderByScheduledAt(run)) {
            runTestDateIds.add(td.getId());
        }

        // Build summary counters per test for this run's next-test distribution.
        // Initialize with zeros for every course test.
        int[] upNextByTestId = new int[tests.size()];     // how many have this test as next
        int[] secondPlusTryByTestId = new int[tests.size()]; // subset: at least one failure of it

        List<RunOverviewRow> rows = new ArrayList<>();
        for (CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;
            String pace = cu.getPace();

            // Number of non-Demo runs the participant is enrolled in.
            int courseRunCount = 0;
            for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunCount++;
            }

            // --- Unit progress ---
            List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
            Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
            int completed = 0;
            for (UnitProgress up : unitProgresses) {
                progressByUnitId.put(up.getUnit().getId(), up);
                if (up.getFinishedAt() != null) completed++;
            }

            // Test analysis across whole course history (all non-Demo runs).
            List<TestRegistration> registrations =
                    testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());

            Set<Long> passedTestIds = new HashSet<>();        // tests ever passed
            Set<Long> nextTestIds  = new HashSet<>();         // candidate "next" (not yet passed)
            int totalTestFailures  = 0;                       // Requirement 1: total failed sittings count
            long lastAttendedDate  = -1;                      // epoch day of last attended (-1 if none)
            boolean anyFutureReg   = false;                   // has any registration in the future

            for (TestRegistration tr : registrations) {
                Long testId = tr.getTest().getId();
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);

                // Passed check.
                boolean thisPassed = result != null && Boolean.TRUE.equals(result.getPassed());
                if (thisPassed) passedTestIds.add(testId);

                // Count failed sittings (attended AND graded as fail specifically).
                // A test with no recorded pass/fail decision is NOT a failed sitting.
                if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                    totalTestFailures++;
                }

                // Track last attended date for Requirement 3.
                if (result != null && result.isAttended()) {
                    LocalDate attDate = result.getRecordedAt().toLocalDate();
                    long epochDay = attDate.toEpochDay();
                    if (lastAttendedDate == -1 || epochDay > lastAttendedDate) {
                        lastAttendedDate = epochDay;
                    }
                }

                // Check for future registrations: a registration whose associated test_date
                // has a scheduled_at in the future qualifies, regardless of whether it's
                // for this run or another (the column header is "Registered ahead" not
                // "Registered ahead in this run").
                TestDate td = tr.getTestDate();
                if (td != null && td.getScheduledAt() != null
                        && td.getScheduledAt().isAfter(LocalDateTime.now())) {
                    anyFutureReg = true;
                }
            }

            // Passed tests are removed from the candidate set to derive next-test.
            // Next-test computation: all course tests minus those they've passed.
            nextTestIds.addAll(
                    tests.stream()
                            .map(Test::getId)
                            .collect(java.util.stream.Collectors.toSet()));
            nextTestIds.removeAll(passedTestIds);

            // Identify the "next test" (lowest running number among not-yet-passed).
            Test nextTest = null;
            for (Test t : tests) {
                if (nextTestIds.contains(t.getId())) {
                    nextTest = t;   // first match IS lowest numbered since list is sorted
                    break;
                }
            }

            // If every test is passed, no next test.

            // Requirement 2: open failures = failed sittings of the next test.
            int openFailures = -1; // sentinel "no number"
            if (nextTest != null) {
                openFailures = 0;
                for (TestRegistration tr : registrations) {
                    if (tr.getTest().getId().equals(nextTest.getId())) {
                        TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                        if (result != null && result.isAttended() && Boolean.FALSE.equals(result.getPassed())) {
                            openFailures++;
                        }
                    }
                }
            }

            // Requirement 3: days since last attended.
            long daysSince = -1; // sentinel "no number"
            if (lastAttendedDate != -1) {
                daysSince = LocalDate.now().toEpochDay() - lastAttendedDate;
            }

            // Status: same logic as the instructor overview.
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()),
                        unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            for (Test test : tests) {
                TestRegistration reg = registrations.stream()
                        .filter(tr -> tr.getTest().getId().equals(test.getId()))
                        .findFirst().orElse(null);
                TestResult result = reg != null ? testResultRepository.findByTestRegistration(reg).orElse(null)
                        : null;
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

            // Next unit / next test strings for reference.
            String nextUnitStr = "\u2014";
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnitStr = unit.getTitle();
                    break;
                }
            }

            String nextTestStr = "\u2014";
            if (nextTest != null) {
                nextTestStr = nextTest.getTitle();
            }

            rows.add(new RunOverviewRow(user, pace, courseRunCount,
                    completed, totalUnits,
                    passedTestIds.size(), // testsPassed
                    registrations.stream().map(tr -> tr.getTest()).distinct().collect(java.util.stream.Collectors.toSet()).size(), // testsRegistered
                    totalTestFailures,    // testFailures (Requirement 1)
                    openFailures,         // Requirement 2
                    daysSince,            // Requirement 3
                    anyFutureReg,         // Requirement 4
                    overall.label(),
                    overall.cssClass(),
                    nextUnitStr,
                    nextTestStr));

            // --- Accumulate next-test summary (Requirement 6) ---
            if (nextTest != null) {
                for (int i = 0; i < tests.size(); i++) {
                    if (tests.get(i).getId().equals(nextTest.getId())) {
                        upNextByTestId[i]++;
                        // Second-or-later: does this participant have at least one failure of nextTest?
                        boolean hasFailure = false;
                        for (TestRegistration tr : registrations) {
                            if (tr.getTest().getId().equals(nextTest.getId())) {
                                TestResult res = testResultRepository.findByTestRegistration(tr).orElse(null);
                                if (res != null && res.isAttended() && Boolean.FALSE.equals(res.getPassed())) {
                                    hasFailure = true;
                                    break;
                                }
                            }
                        }
                        if (hasFailure) secondPlusTryByTestId[i]++;
                    }
                }
            }
        }

        return new CourseRunOverviewResult(rows, upNextByTestId, secondPlusTryByTestId);
    }
}
