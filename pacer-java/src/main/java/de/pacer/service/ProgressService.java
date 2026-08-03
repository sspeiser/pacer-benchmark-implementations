package de.pacer.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import org.springframework.stereotype.Service;

import java.time.*;
import java.time.temporal.*;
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

    /** Per-student row for the run overview — metrics over whole-course history. */
    public record RunParticipantOverviewRow(
            User user,
            int courseRunCount,
            int unitsCompleted,
            int totalUnits,
            int testsPassed,
            int testsFailedTotal,
            Integer openFailures,          // null = no next test
            Integer daysSinceLastAttended, // null = never attended
            boolean hasRegisteredAhead,
            ParticipantStatus status
    ) {}

    /** Next-test summary for a run: one entry per course test. */
    public record TestNextSummary(int upNext, int secondPlusTry) {}

    /** Run-scoped overview: metrics over whole-course history for the run's participants. */
    public List<RunParticipantOverviewRow> getRunOverview(Course course,
                                                          CourseRun run,
                                                          List<de.pacer.domain.CourseUser> participants) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();

        // All non-Demo test registrations for the entire course (pre-fetched).
        List<TestRegistration> allRegs = testRegistrationRepository.findAllByCourseIdWithTestExcludingDemo(course.getId());
        LocalDateTime now = LocalDateTime.now(BERLIN);
        LocalDate today = LocalDate.now(BERLIN);

        // Pre-fetch all unit progress for the entire course with units eagerly loaded.
        Map<Long, List<UnitProgress>> upByUserId = new HashMap<>();
        for (UnitProgress up : unitProgressRepository.findAllByCourseWithUnit(course.getId())) {
            upByUserId.computeIfAbsent(up.getUser().getId(), k -> new ArrayList<>()).add(up);
        }

        List<RunParticipantOverviewRow> rows = new ArrayList<>();
        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;

            // --- Units completed ---
            int unitsCompleted = 0;
            for (UnitProgress up : upByUserId.getOrDefault(user.getId(), List.of())) {
                if (up.getFinishedAt() != null) unitsCompleted++;
            }

            // --- Collect this user's registrations across the course ---
            List<TestRegistration> userRegs = new ArrayList<>();
            for (TestRegistration tr : allRegs) {
                if (tr.getUser().getId().equals(user.getId())) userRegs.add(tr);
            }

            // --- Number of non-Demo course runs this participant is enrolled in ---
            int courseRunCount = 0;
            for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId())) {
                if (!"demo".equalsIgnoreCase(e.getCourseRun().getStatus())) courseRunCount++;
            }

            // --- Count total failed sittings and tests passed (distinct) ---
            int totalFailedSittings = 0;
            Set<Long> passedTestIds = new HashSet<>();
            for (TestRegistration tr : userRegs) {
                TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (r != null && r.isAttended()) {
                    totalFailedSittings += Boolean.FALSE.equals(r.getPassed()) ? 1 : 0;
                    if (Boolean.TRUE.equals(r.getPassed())) passedTestIds.add(tr.getTest().getId());
                }
            }

            // --- Next test: first not-yet-passed by running number ---
            List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);
            String nextTestTitle = null;
            for (Test t : allTests) {
                if (!passedTestIds.contains(t.getId())) { nextTestTitle = t.getTitle(); break; }
            }

            // --- Open failures: failed sittings of the next test ---
            Integer openFailures = null;
            if (nextTestTitle != null) {
                int count = 0;
                for (TestRegistration tr : userRegs) {
                    TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (tr.getTest().getTitle().equals(nextTestTitle) && r != null
                            && r.isAttended() && Boolean.FALSE.equals(r.getPassed())) count++;
                }
                openFailures = count;
            }

            // --- Days since last attended ---
            Integer daysSinceLastAttended = null;
            LocalDate lastAttendedDate = null;
            for (TestRegistration tr : userRegs) {
                TestDate td = tr.getTestDate();
                if (td != null) {
                    TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (r != null && r.isAttended()) {
                        LocalDate d = td.getScheduledAt().toLocalDate();
                        if (lastAttendedDate == null || d.isAfter(lastAttendedDate)) lastAttendedDate = d;
                    }
                }
            }
            if (lastAttendedDate != null) daysSinceLastAttended = (int) ChronoUnit.DAYS.between(lastAttendedDate, today);

            // --- Registered ahead: any future registration date ---
            boolean hasRegisteredAhead = false;
            for (TestRegistration tr : userRegs) {
                TestDate td = tr.getTestDate();
                if (td != null && td.getScheduledAt().isAfter(now)) { hasRegisteredAhead = true; break; }
            }

            // --- Overall status (same logic as getInstructorOverview) ---
            String pace = cu.getPace();
            Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
            int unitsOverdue = 0;
            List<UnitProgress> myUPS = upByUserId.getOrDefault(user.getId(), List.of());
            for (Unit u : units) {
                UnitProgress up = myUPS.stream().filter(u2 -> u2.getUnit().getId().equals(u.getId())).findFirst().orElse(null);
                UnitStatus us = calculateUnitStatus(up, unitSchedule.get(u.getId()), now);
                if (us == UnitStatus.OVERDUE || us == UnitStatus.BEHIND) unitsOverdue++;
            }

            Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
            Set<Long> regIdsByTestId = new HashSet<>();
            for (TestRegistration tr : userRegs) regIdsByTestId.add(tr.getTest().getId());
            int testsOverdue = 0;
            for (Test t : allTests) {
                TestRegistration reg = regIdsByTestId.contains(t.getId())
                        ? userRegs.stream().filter(tr -> tr.getTest().getId().equals(t.getId())).findFirst().orElse(null)
                        : null;
                TestResult res = reg != null ? testResultRepository.findByTestRegistration(reg).orElse(null) : null;
                TestStatus ts = calculateTestStatus(reg, res, testSchedule.get(t.getId()), now);
                if (ts == TestStatus.OVERDUE || ts == TestStatus.FAILED) testsOverdue++;
            }

            ParticipantStatus overall;
            if (unitsOverdue >= 4 || testsOverdue >= 2) {
                overall = ParticipantStatus.RED;
            } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                overall = ParticipantStatus.YELLOW;
            } else {
                overall = ParticipantStatus.GREEN;
            }

            rows.add(new RunParticipantOverviewRow(user, courseRunCount, unitsCompleted, totalUnits,
                    passedTestIds.size(), totalFailedSittings, openFailures, daysSinceLastAttended, hasRegisteredAhead, overall));
        }
        return rows;
    }

    /** Next-test distribution for a run's participants. */
    public Map<Test, TestNextSummary> computeNextTestSummary(Course course, List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<TestRegistration> allRegs = testRegistrationRepository.findAllByCourseIdWithTestExcludingDemo(course.getId());

        Map<Test, TestNextSummary> summary = new LinkedHashMap<>();
        for (Test t : tests) { summary.put(t, new TestNextSummary(0, 0)); }

        for (de.pacer.domain.CourseUser cu : participants) {
            User user = cu.getUser();
            if (user.isStaff()) continue;

            List<TestRegistration> userRegs = new ArrayList<>();
            for (TestRegistration tr : allRegs) {
                if (tr.getUser().getId().equals(user.getId())) userRegs.add(tr);
            }

            // Determine next test
            Set<Long> passedIds = new HashSet<>();
            for (TestRegistration tr : userRegs) {
                TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (r != null && r.isAttended() && Boolean.TRUE.equals(r.getPassed())) passedIds.add(tr.getTest().getId());
            }
            String nextTitle = null;
            for (Test t : tests) {
                if (!passedIds.contains(t.getId())) { nextTitle = t.getTitle(); break; }
            }

            // Count failed sittings of next test
            int failCount = 0;
            if (nextTitle != null) {
                for (TestRegistration tr : userRegs) {
                    TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                    if (tr.getTest().getTitle().equals(nextTitle) && r != null
                            && r.isAttended() && Boolean.FALSE.equals(r.getPassed())) failCount++;
                }
            }

            for (Map.Entry<Test, TestNextSummary> e : summary.entrySet()) {
                if (nextTitle != null && e.getKey().getTitle().equals(nextTitle)) {
                    int up = nextTitle != null ? e.getValue().upNext + 1 : e.getValue().upNext;
                    int s2 = (failCount > 0) ? e.getValue().secondPlusTry + 1 : e.getValue().secondPlusTry;
                    e.setValue(new TestNextSummary(up, s2));
                }
            }
        }
        return summary;
    }

    /** Data for the instructor student-detail page. */
    public record StudentDetailData(
            User user,
            String pace,
            ParticipantStatus status,
            Integer courseRunCount,
            Integer unitsCompleted,
            Integer totalUnits,
            Integer testsPassed,
            Integer totalTests,
            Integer testsFailedTotal,
            Integer openFailures,
            Integer daysSinceLastAttended,
            Boolean hasRegisteredAhead,
            String nextTestTitle,
            List<CourseRunInfo> courseRuns,
            List<UnitProgressRow> finishedUnits,
            List<UnitProgressRow> inProgressUnits,
            List<TestSitting> testHistory
    ) {
        public record CourseRunInfo(String title, LocalDate startDate, LocalDate endDate, String statusLabel, int sequence) {}
        public record UnitProgressRow(String unitTitle, LocalDateTime startedAt, LocalDateTime finishedAt) {}
        public record TestSitting(String testTitle, Long testNumber, LocalDateTime testDate,
                                  Boolean attended, Double percentage, Boolean passed,
                                  String note) {}
    }

    /** Compute the full student-detail data for a participant across their whole course history. */
    public StudentDetailData getStudentDetail(Course course, de.pacer.domain.CourseUser cu, User user) {
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        int totalUnits = units.size();

        // Pace and status from the CourseUser record.
        String pace = cu.getPace();

        // --- Course runs the student is enrolled in ---
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        List<StudentDetailData.CourseRunInfo> courseRuns = new ArrayList<>();
        int courseRunCount = 0;
        for (CourseRunEnrollment e : enrollments) {
            CourseRun run = e.getCourseRun();
            courseRuns.add(new StudentDetailData.CourseRunInfo(
                    run.getTitle(), run.getStartDate(), run.getEndDate(), run.getStatusLabel(), e.getSequence()));
            if (!"demo".equalsIgnoreCase(run.getStatus())) courseRunCount++;
        }

        // --- Aggregate test registrations across the course (excluding Demo runs) ---
        List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseIdExcludingDemo(user, course.getId());
        int totalTests = registrations.size();

        // Collect results and compute stats.
        Set<Long> passedTestIds = new HashSet<>();
        Set<Long> failedTestIds = new HashSet<>();
        int testsFailedTotal = 0;
        for (TestRegistration tr : registrations) {
            TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
            if (r != null && r.isAttended()) {
                if (Boolean.TRUE.equals(r.getPassed())) {
                    passedTestIds.add(tr.getTest().getId());
                } else if (Boolean.FALSE.equals(r.getPassed())) {
                    failedTestIds.add(tr.getTest().getId());
                    testsFailedTotal++;
                }
            }
        }
        failedTestIds.removeAll(passedTestIds);
        int testsPassed = passedTestIds.size();

        // --- Next test (first not-yet-passed) ---
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);
        String nextTestTitle = null;
        for (Test t : allTests) {
            if (!passedTestIds.contains(t.getId())) { nextTestTitle = t.getTitle(); break; }
        }

        // --- Open failures: failed sittings of the next test ---
        Integer openFailures = null;
        if (nextTestTitle != null) {
            int count = 0;
            for (TestRegistration tr : registrations) {
                TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (tr.getTest().getTitle().equals(nextTestTitle) && r != null
                        && r.isAttended() && Boolean.FALSE.equals(r.getPassed())) count++;
            }
            openFailures = count;
        }

        // --- Days since last attended ---
        LocalDateTime now = LocalDateTime.now(BERLIN);
        LocalDate today = LocalDate.now(BERLIN);
        Integer daysSinceLastAttended = null;
        LocalDate lastAttendedDate = null;
        for (TestRegistration tr : registrations) {
            TestDate td = tr.getTestDate();
            if (td != null) {
                TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
                if (r != null && r.isAttended()) {
                    LocalDate d = td.getScheduledAt().toLocalDate();
                    if (lastAttendedDate == null || d.isAfter(lastAttendedDate)) lastAttendedDate = d;
                }
            }
        }
        if (lastAttendedDate != null) daysSinceLastAttended = (int) ChronoUnit.DAYS.between(lastAttendedDate, today);

        // --- Registered ahead: any future test date they're registered for ---
        boolean hasRegisteredAhead = false;
        for (TestRegistration tr : registrations) {
            TestDate td = tr.getTestDate();
            if (td != null && td.getScheduledAt().isAfter(now)) { hasRegisteredAhead = true; break; }
        }

        // --- Unit progress across all runs ---
        List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        List<StudentDetailData.UnitProgressRow> finishedUnits = new ArrayList<>();
        List<StudentDetailData.UnitProgressRow> inProgressUnits = new ArrayList<>();
        for (UnitProgress up : unitProgresses) {
            if (up.getFinishedAt() != null) {
                finishedUnits.add(new StudentDetailData.UnitProgressRow(up.getUnit().getTitle(), up.getStartedAt(), up.getFinishedAt()));
            } else if (up.getStartedAt() != null) {
                inProgressUnits.add(new StudentDetailData.UnitProgressRow(up.getUnit().getTitle(), up.getStartedAt(), null));
            }
        }

        // --- Overall status ---
        LocalDateTime nowLocal = LocalDateTime.now(BERLIN);
        Map<Long, LocalDateTime> unitSchedule = buildUnitSchedule(course, pace, user);
        int unitsOverdue = 0;
        for (Unit u : units) {
            UnitProgress up = unitProgresses.stream()
                    .filter(u2 -> u2.getUnit().getId().equals(u.getId())).findFirst().orElse(null);
            UnitStatus us = calculateUnitStatus(up, unitSchedule.get(u.getId()), nowLocal);
            if (us == UnitStatus.OVERDUE || us == UnitStatus.BEHIND) unitsOverdue++;
        }

        Map<Long, LocalDateTime> testSchedule = buildTestSchedule(course, pace, user);
        int testsOverdue = 0;
        for (Test t : allTests) {
            TestRegistration reg = registrations.stream()
                    .filter(r -> r.getTest().getId().equals(t.getId())).findFirst().orElse(null);
            TestResult res = reg != null ? testResultRepository.findByTestRegistration(reg).orElse(null) : null;
            TestStatus ts = calculateTestStatus(reg, res, testSchedule.get(t.getId()), nowLocal);
            if (ts == TestStatus.OVERDUE || ts == TestStatus.FAILED) testsOverdue++;
        }

        ParticipantStatus overallStatus;
        if (unitsOverdue >= 4 || testsOverdue >= 2) {
            overallStatus = ParticipantStatus.RED;
        } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
            overallStatus = ParticipantStatus.YELLOW;
        } else {
            overallStatus = ParticipantStatus.GREEN;
        }

        // --- Test history: one row per registration sitting ---
        List<StudentDetailData.TestSitting> testHistory = new ArrayList<>();
        for (TestRegistration tr : registrations) {
            TestDate td = tr.getTestDate();
            TestResult r = testResultRepository.findByTestRegistration(tr).orElse(null);
            Boolean attended = null;
            Double percentage = null;
            Boolean passed = null;
            String note = null;
            if (r != null) {
                attended = r.isAttended();
                percentage = r.getPercentage();
                passed = r.getPassed();
                note = r.getNotes();
            }
            testHistory.add(new StudentDetailData.TestSitting(
                    tr.getTest().getTitle(),
                    Long.valueOf(tr.getTest().getRunningNumber()),
                    td != null ? td.getScheduledAt() : null,
                    attended, percentage, passed, note));
        }

        return new StudentDetailData(user, pace, overallStatus, courseRunCount, unitsCompleted(unitProgresses),
                totalUnits, testsPassed, totalTests, testsFailedTotal, openFailures,
                daysSinceLastAttended, hasRegisteredAhead, nextTestTitle,
                courseRuns, finishedUnits, inProgressUnits, testHistory);
    }

    private int unitsCompleted(List<UnitProgress> unitProgresses) {
        int count = 0;
        for (UnitProgress up : unitProgresses) {
            if (up.getFinishedAt() != null) count++;
        }
        return count;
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
}
