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

    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        if (registration == null) {
            return notTakenStatus(dueDate, now);
        }
        // A recorded absence means the test was not taken. Attendance is
        // authoritative: any stray pass/fail value stored against it is
        // ignored. Such a test falls due like one never registered for, but
        // it is never a failure.
        if (result != null && !result.isAttended()) {
            return notTakenStatus(dueDate, now);
        }
        if (result != null) {
            if (Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
            if (Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        }
        // Registered or attended, but no pass-or-fail decision recorded yet:
        // awaiting a grade, never failed and never overdue.
        return TestStatus.REGISTERED;
    }

    // A test that was never registered for, or was recorded as absent, is "not
    // taken": not yet due before its due date, overdue after it.
    private TestStatus notTakenStatus(LocalDateTime dueDate, LocalDateTime now) {
        boolean overdue = dueDate != null && now.isAfter(dueDate);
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
            int unitsStarted,
            int unitsCompleted,
            int totalUnits,
            int goalsAchieved,
            int totalGoals,
            int testsRegistered,
            int testsPassed,
            ParticipantStatus status,
            int testsFailed,
            int courseRuns,
            Unit nextUnit,
            Test nextTest,
            int testFailures,
            Integer openFailures,
            Long daysSinceLastAttended,
            boolean registeredAhead
    ) {}

    /**
     * One row of the run overview's next-test summary: for a single course test,
     * how many of the run's participants have that test up next, and how many of
     * those are on a second-or-later try (have at least one failed sitting of it).
     */
    public record NextTestSummaryRow(
            Test test,
            int upNext,
            int secondOrLater
    ) {}

    /**
     * A participant's per-test progress aggregated by test number across every
     * run they are enrolled in: one pass/fail badge per test number. The
     * representative registration/result is used for rendering details (points,
     * unregister actions) and is chosen from the aggregated registrations.
     */
    public record AggregatedTest(
            TestStatus status,
            TestRegistration registration,
            TestResult result
    ) {}

    /**
     * Aggregates a participant's registrations for one test number into a single
     * status: passed if any attended result passed, failed if none passed but some
     * attended result failed, awaiting a grade if a registration exists without a
     * recorded pass/fail decision, otherwise (every registration recorded absent)
     * derived from the due date. Recorded absences never count as pass or fail.
     */
    public AggregatedTest aggregateTest(List<TestRegistration> registrations, LocalDateTime dueDate, LocalDateTime now) {
        if (registrations == null || registrations.isEmpty()) {
            return new AggregatedTest(calculateTestStatus(null, null, dueDate, now), null, null);
        }
        boolean anyPassed = false;
        boolean anyFailed = false;
        boolean anyPending = false;
        TestResult passedResult = null;
        TestResult failedResult = null;
        TestResult anyResult = null;
        TestRegistration representativeReg = null;
        for (TestRegistration tr : registrations) {
            if (representativeReg == null) representativeReg = tr;
            Optional<TestResult> opt = testResultRepository.findByTestRegistration(tr);
            if (opt.isEmpty()) {
                // Registered but nothing recorded yet: awaiting a grade.
                anyPending = true;
                continue;
            }
            TestResult r = opt.get();
            if (anyResult == null) anyResult = r;
            if (!r.isAttended()) {
                // Recorded absent: the test was not taken. It never counts as
                // a pass or a fail, whatever is stored against it.
                continue;
            }
            if (Boolean.TRUE.equals(r.getPassed())) {
                anyPassed = true;
                if (passedResult == null) passedResult = r;
            } else if (Boolean.FALSE.equals(r.getPassed())) {
                anyFailed = true;
                if (failedResult == null) failedResult = r;
            } else {
                // Attended but no pass-or-fail decision recorded: awaiting a grade.
                anyPending = true;
            }
        }
        TestStatus status;
        if (anyPassed) {
            status = TestStatus.PASSED;
        } else if (anyFailed) {
            status = TestStatus.FAILED;
        } else if (anyPending) {
            status = TestStatus.REGISTERED;
        } else {
            // Every registration is recorded absent: the test was not taken.
            status = notTakenStatus(dueDate, now);
        }
        TestResult representativeResult = passedResult != null ? passedResult
                : failedResult != null ? failedResult : anyResult;
        return new AggregatedTest(status, representativeReg, representativeResult);
    }

    /**
     * The participant's next not-yet-passed test: the lowest-numbered test of the
     * course for which they have no recorded passing result. A passing result is
     * one where the participant attended and was graded as passed (a failed,
     * missed, merely registered-for or ungraded test does not count as passed).
     * Returns empty if the participant has a passing result for every test.
     */
    public Optional<Test> nextNotYetPassedTest(User user, Course course) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdWithTest(user, course.getId());
        Set<Long> passedTestIds = new HashSet<>();
        for (TestRegistration tr : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                passedTestIds.add(tr.getTest().getId());
            }
        }
        for (Test test : tests) {
            if (!passedTestIds.contains(test.getId())) {
                return Optional.of(test);
            }
        }
        return Optional.empty();
    }

    /**
     * Number of course runs the user is enrolled in that are not Demo runs.
     * Demo-run enrollments never contribute to progression figures (see the
     * multi-run spec), so they are not counted on any overview.
     */
    public int countCourseRuns(User user, Course course) {
        return (int) courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId()).stream()
                .filter(e -> !"demo".equals(e.getCourseRun().getStatus()))
                .count();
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

            List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdWithRun(user, course.getId());
            Map<Long, List<TestRegistration>> registrationsByTestId = new HashMap<>();
            for (TestRegistration tr : registrations) {
                // Results recorded in a Demo run never count toward progression
                // figures on any run's overview.
                if ("demo".equals(tr.getTestDate().getCourseRun().getStatus())) continue;
                registrationsByTestId.computeIfAbsent(tr.getTest().getId(), k -> new ArrayList<>()).add(tr);
            }

            int registered = 0;
            int passed = 0;
            int failed = 0;
            int testFailures = 0;
            LocalDate lastAttendedDate = null;
            boolean registeredAhead = false;

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            int testsOverdue = 0;
            Test nextTest = null;
            for (Test test : tests) {
                List<TestRegistration> regs = registrationsByTestId.getOrDefault(test.getId(), List.of());
                if (!regs.isEmpty()) registered++;
                for (TestRegistration tr : regs) {
                    // A registration for an upcoming test date means the participant
                    // has a test registered ahead of them.
                    if (tr.getTestDate().getScheduledAt().isAfter(now)) {
                        registeredAhead = true;
                    }
                    TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (r != null && r.isAttended()) {
                        // The most recent test the participant actually sat, by its date.
                        LocalDate attended = tr.getTestDate().getScheduledAt().toLocalDate();
                        if (lastAttendedDate == null || attended.isAfter(lastAttendedDate)) {
                            lastAttendedDate = attended;
                        }
                        // Every attended-and-failed sitting counts, even for a test
                        // that was later passed (a no-show never counts as a failure).
                        if (Boolean.FALSE.equals(r.getPassed())) {
                            testFailures++;
                        }
                    }
                }
                AggregatedTest agg = aggregateTest(regs, testSchedule.get(test.getId()), now);
                switch (agg.status()) {
                    case PASSED -> passed++;
                    case FAILED -> { failed++; testsOverdue++; }
                    case OVERDUE -> testsOverdue++;
                    default -> {}
                }
                if (nextTest == null && agg.status() != TestStatus.PASSED) {
                    nextTest = test;
                }
            }

            // Failed sittings of the participant's next test: 0 when they have
            // never failed it, null when they have no next test at all.
            Integer openFailures = null;
            if (nextTest != null) {
                int open = 0;
                for (TestRegistration tr : registrationsByTestId.getOrDefault(nextTest.getId(), List.of())) {
                    TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (r != null && r.isAttended() && Boolean.FALSE.equals(r.getPassed())) {
                        open++;
                    }
                }
                openFailures = open;
            }

            // Whole days since the most recent attended test; null when never attended.
            Long daysSinceLastAttended = lastAttendedDate == null
                    ? null
                    : ChronoUnit.DAYS.between(lastAttendedDate, now.toLocalDate());

            int courseRuns = countCourseRuns(user, course);

            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            for (Unit unit : units) {
                UnitStatus status = calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                if (status == UnitStatus.OVERDUE || status == UnitStatus.BEHIND) unitsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            Unit nextUnit = null;
            for (Unit unit : units) {
                UnitProgress up = progressByUnitId.get(unit.getId());
                if (up == null || up.getFinishedAt() == null) {
                    nextUnit = unit;
                    break;
                }
            }

            rows.add(new ParticipantOverviewRow(user, pace, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, overall, failed, courseRuns, nextUnit, nextTest,
                    testFailures, openFailures, daysSinceLastAttended, registeredAhead));
        }
        return rows;
    }

    /**
     * The run overview's next-test summary: for each test of the course, how many
     * of this run's participants have that test up next (as their next not-yet-
     * passed test), and how many of those are on a second-or-later try (have at
     * least one failed sitting of it). Every course test is listed, including
     * those with an up-next count of zero. Participants who have passed every
     * test have no next test and contribute to no row.
     */
    public List<NextTestSummaryRow> buildNextTestSummary(Course course, List<ParticipantOverviewRow> rows) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, Integer> upNext = new HashMap<>();
        Map<Long, Integer> secondOrLater = new HashMap<>();
        for (ParticipantOverviewRow row : rows) {
            Test next = row.nextTest();
            if (next == null) continue;
            Long testId = next.getId();
            upNext.merge(testId, 1, Integer::sum);
            // A participant's open-failures figure is exactly the number of failed
            // sittings of their next test, so a positive value means a repeat try.
            if (row.openFailures() != null && row.openFailures() > 0) {
                secondOrLater.merge(testId, 1, Integer::sum);
            }
        }
        List<NextTestSummaryRow> summary = new ArrayList<>();
        for (Test test : tests) {
            summary.add(new NextTestSummaryRow(test,
                    upNext.getOrDefault(test.getId(), 0),
                    secondOrLater.getOrDefault(test.getId(), 0)));
        }
        return summary;
    }

    // =========================================================================
    // Student detail page
    // =========================================================================

    /**
     * One row of the student detail page's unit progress: a unit the student has
     * finished (finishedAt set) or started but not finished (in progress).
     */
    public record StudentUnitRow(Unit unit, LocalDateTime finishedAt) {
        public boolean isFinished() { return finishedAt != null; }
    }

    /**
     * One test sitting on the student detail page: a registration together with
     * its recorded result, if any. A registration without a result is still
     * awaiting a result. Attendance, score, pass/fail and note are the raw
     * recorded facts, not a derived status.
     */
    public record StudentSitting(TestRegistration registration, TestResult result) {
        public Test getTest() { return registration.getTest(); }

        public LocalDateTime getTestDate() { return registration.getTestDate().getScheduledAt(); }

        /** Recorded attendance: "yes" when attended, "no" when a recorded no-show, blank when no result yet. */
        public String getAttendanceLabel() {
            if (result == null) return "";
            return result.isAttended() ? "yes" : "no";
        }

        /** Score as a percentage, formatted (e.g. "51%"); blank when no score recorded. */
        public String getScoreLabel() {
            if (result == null || result.getPoints() == null) return "";
            double p = result.getPoints();
            if (p == Math.floor(p) && !Double.isInfinite(p)) {
                return String.valueOf((long) p) + "%";
            }
            return String.format(java.util.Locale.ROOT, "%.1f%%", p);
        }

        /**
         * The recorded pass/fail as text: "passed" / "failed" for attended,
         * graded sittings; "awaiting" when no result or no pass/fail decision
         * has been recorded; blank for a recorded no-show (never a pass/fail).
         */
        public String getResultLabel() {
            if (result == null) return "awaiting";
            if (!result.isAttended()) return "";
            if (Boolean.TRUE.equals(result.getPassed())) return "passed";
            if (Boolean.FALSE.equals(result.getPassed())) return "failed";
            return "awaiting";
        }

        /** Whether the sitting has a recorded result at all. */
        public boolean isAwaiting() { return result == null; }
    }

    /**
     * Everything the instructor's read-only student detail page shows for one
     * student across their whole history in a course: the same headline
     * statistics the run overview computes, their enrolled course runs, their
     * finished and in-progress units, and their full test sitting history.
     */
    public record StudentDetail(
            User student,
            String pace,
            ParticipantOverviewRow stats,
            int totalTests,
            List<CourseRunEnrollment> courseRuns,
            List<StudentUnitRow> finishedUnits,
            List<StudentUnitRow> inProgressUnits,
            List<StudentSitting> sittings
    ) {}

    /**
     * Builds the student detail page data for one student over their whole
     * history in the course. The headline statistics are computed by the same
     * code that powers the run overview, so the figures always match. {@code cu}
     * may be null for an enrolled user without a course_user row; a synthetic
     * record with the default pace is used then, exactly as on the overviews.
     */
    public StudentDetail getStudentDetail(Course course, User student, CourseUser cu) {
        String pace = (cu != null && cu.getPace() != null) ? cu.getPace() : "normal";
        if (cu == null) {
            cu = new CourseUser();
            cu.setCourse(course);
            cu.setPace("normal");
        }
        cu.setUser(student);
        ParticipantOverviewRow stats = getInstructorOverview(course, List.of(cu)).get(0);

        List<CourseRunEnrollment> courseRuns = courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId())
                .stream()
                .sorted(Comparator.comparingInt(CourseRunEnrollment::getSequence))
                .toList();

        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId())) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }
        List<StudentUnitRow> finishedUnits = new ArrayList<>();
        List<StudentUnitRow> inProgressUnits = new ArrayList<>();
        for (Unit unit : unitRepository.findByCourseOrderByRunningNumber(course)) {
            UnitProgress up = progressByUnitId.get(unit.getId());
            if (up == null || up.getStartedAt() == null) continue;
            if (up.getFinishedAt() != null) {
                finishedUnits.add(new StudentUnitRow(unit, up.getFinishedAt()));
            } else {
                inProgressUnits.add(new StudentUnitRow(unit, null));
            }
        }

        List<StudentSitting> sittings = testRegistrationRepository.findByUserAndCourseIdWithTest(student, course.getId())
                .stream()
                .sorted(Comparator.comparingInt((TestRegistration tr) -> tr.getTest().getRunningNumber())
                        .thenComparing(tr -> tr.getTestDate().getScheduledAt()))
                .map(tr -> new StudentSitting(tr, testResultRepository.findByTestRegistration(tr).orElse(null)))
                .toList();

        int totalTests = testRepository.findByCourseOrderByRunningNumber(course).size();
        return new StudentDetail(student, pace, stats, totalTests, courseRuns, finishedUnits, inProgressUnits, sittings);
    }
}
