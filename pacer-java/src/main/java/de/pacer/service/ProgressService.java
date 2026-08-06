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
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        // Attendance is authoritative: an absence is a test not taken, even if
        // contradictory grading data happens to be present.
        if (result != null && !result.isAttended()) {
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }
        if (result != null && Boolean.TRUE.equals(result.getPassed())) return TestStatus.PASSED;
        if (result != null && Boolean.FALSE.equals(result.getPassed())) return TestStatus.FAILED;
        // Registration (and an attended result without a decision) awaits grading,
        // regardless of the due date. A percentage alone is not a decision.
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
            long courseRunCount,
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

    /**
     * Metrics used only by a course-run overview.  Unlike the course-wide
     * overview's "failed" count, failures here count every failed sitting.
     */
    public record CourseRunParticipantRow(
            User user, long courseRunCount, int unitsCompleted, int totalUnits,
            int testsPassed, ParticipantStatus status, int testFailures,
            Integer openFailures, Long daysSinceLastAttended,
            boolean registeredAhead, Long nextTestId) {}

    public record NextTestSummaryRow(Test test, int upNext, int secondOrLaterTry) {}

    public List<CourseRunParticipantRow> getCourseRunOverview(Course course,
                                                                List<de.pacer.domain.CourseUser> participants) {
        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, Integer> upNext = new HashMap<>();
        Map<Long, Integer> secondOrLater = new HashMap<>();
        List<CourseRunParticipantRow> rows = new ArrayList<>();
        LocalDateTime now = LocalDateTime.now();

        // Reuse the established progress and status calculations.  The extra
        // test metrics below deliberately inspect every sitting, rather than a
        // selected/latest result.
        Map<Long, ParticipantOverviewRow> overviewByUserId = getInstructorOverview(course, participants).stream()
                .collect(Collectors.toMap(row -> row.user().getId(), row -> row));
        for (de.pacer.domain.CourseUser participant : participants) {
            User student = participant.getUser();
            ParticipantOverviewRow overview = overviewByUserId.get(student.getId());
            if (overview == null) continue;

            List<TestRegistration> registrations = testRegistrationRepository
                    .findProgressionByUserAndCourseId(student, course.getId());
            Set<Long> passedTestIds = new HashSet<>();
            Map<Long, Integer> failuresByTestId = new HashMap<>();
            LocalDateTime lastAttended = null;
            boolean registeredAhead = false;
            for (TestRegistration registration : registrations) {
                TestResult result = testResultRepository.findByTestRegistration(registration).orElse(null);
                if (registration.getTestDate().getScheduledAt().isAfter(now)) registeredAhead = true;
                if (result == null || !result.isAttended()) continue;

                LocalDateTime attendedAt = registration.getTestDate().getScheduledAt();
                if (lastAttended == null || attendedAt.isAfter(lastAttended)) lastAttended = attendedAt;
                if (Boolean.TRUE.equals(result.getPassed())) passedTestIds.add(registration.getTest().getId());
                if (Boolean.FALSE.equals(result.getPassed())) {
                    failuresByTestId.merge(registration.getTest().getId(), 1, Integer::sum);
                }
            }

            Test nextTest = tests.stream().filter(test -> !passedTestIds.contains(test.getId())).findFirst().orElse(null);
            Integer openFailures = nextTest == null ? null : failuresByTestId.getOrDefault(nextTest.getId(), 0);
            if (nextTest != null) {
                upNext.merge(nextTest.getId(), 1, Integer::sum);
                if (openFailures > 0) secondOrLater.merge(nextTest.getId(), 1, Integer::sum);
            }
            int failures = failuresByTestId.values().stream().mapToInt(Integer::intValue).sum();
            Long daysSinceLastAttended = lastAttended == null ? null
                    : ChronoUnit.DAYS.between(lastAttended.toLocalDate(), now.toLocalDate());
            rows.add(new CourseRunParticipantRow(student, overview.courseRunCount(), overview.unitsCompleted(),
                    overview.totalUnits(), overview.testsPassed(), overview.status(), failures, openFailures,
                    daysSinceLastAttended, registeredAhead, nextTest == null ? null : nextTest.getId()));
        }
        return rows;
    }

    public List<NextTestSummaryRow> getNextTestSummary(Course course,
                                                        List<CourseRunParticipantRow> rows) {
        Map<Long, Integer> upNext = new HashMap<>();
        Map<Long, Integer> secondOrLater = new HashMap<>();
        for (CourseRunParticipantRow row : rows) {
            if (row.nextTestId() == null) continue;
            upNext.merge(row.nextTestId(), 1, Integer::sum);
            if (row.openFailures() != null && row.openFailures() > 0) {
                secondOrLater.merge(row.nextTestId(), 1, Integer::sum);
            }
        }
        return testRepository.findByCourseOrderByRunningNumber(course).stream()
                .map(test -> new NextTestSummaryRow(test, upNext.getOrDefault(test.getId(), 0),
                        secondOrLater.getOrDefault(test.getId(), 0)))
                .toList();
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
            // Staff accounts are never progression participants.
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

            // Results belong to the participant's course history, not to the run
            // currently being viewed. Demo-run registrations are deliberately not
            // progression data.
            List<TestRegistration> registrations = testRegistrationRepository.findProgressionByUserAndCourseId(user, course.getId());
            Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
            Map<Integer, Boolean> outcomeByTestNumber = new HashMap<>();
            for (TestRegistration tr : registrations) {
                TestResult result = testResultRepository.findByTestRegistration(tr).orElse(null);
                int number = tr.getTest().getRunningNumber();
                // Only an attended, graded attempt has an outcome. A pass takes
                // precedence over an earlier/later attended failed attempt.
                if (result != null && result.isAttended() && result.getPassed() != null
                        && (Boolean.TRUE.equals(result.getPassed()) || !outcomeByTestNumber.containsKey(number))) {
                    outcomeByTestNumber.put(number, result.getPassed());
                    registrationByTestId.put(tr.getTest().getId(), tr);
                } else if (!registrationByTestId.containsKey(tr.getTest().getId())) {
                    registrationByTestId.put(tr.getTest().getId(), tr);
                }
            }
            int registered = (int) registrations.stream().map(tr -> tr.getTest().getRunningNumber()).distinct().count();
            int passed = (int) outcomeByTestNumber.values().stream().filter(Boolean.TRUE::equals).count();
            int failed = (int) outcomeByTestNumber.values().stream().filter(Boolean.FALSE::equals).count();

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

            String nextUnit = units.stream()
                    .filter(unit -> progressByUnitId.get(unit.getId()) == null || progressByUnitId.get(unit.getId()).getFinishedAt() == null)
                    .map(Unit::getTitle).findFirst().orElse("—");
            String nextTest = tests.stream()
                    .filter(test -> {
                        TestRegistration registration = registrationByTestId.get(test.getId());
                        TestResult result = registration == null ? null : testResultRepository.findByTestRegistration(registration).orElse(null);
                        return result == null || !result.isAttended() || !Boolean.TRUE.equals(result.getPassed());
                    }).map(Test::getTitle).findFirst().orElse("—");

            long courseRunCount = courseRunEnrollmentRepository.countNonDemoByUserAndCourseId(user, course.getId());
            rows.add(new ParticipantOverviewRow(user, pace, courseRunCount, started, completed, totalUnits,
                    goalsAchieved, totalGoals, registered, passed, failed, nextUnit, nextTest, overall));
        }
        return rows;
    }
}
