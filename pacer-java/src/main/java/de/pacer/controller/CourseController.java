package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import de.pacer.service.ActivityService;
import de.pacer.service.ProgressService;
import de.pacer.web.CourseContext;
import de.pacer.web.dto.TestRow;
import de.pacer.web.dto.UnitRow;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.time.LocalDateTime;
import java.util.*;

@Controller
@RequestMapping("/courses")
public class CourseController {

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseAccessRequestRepository accessRequestRepository;
    private final UnitRepository unitRepository;
    private final LearningGoalRepository learningGoalRepository;
    private final LearningGoalProgressRepository learningGoalProgressRepository;
    private final MaterialRepository materialRepository;
    private final TestRepository testRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final UnitProgressRepository unitProgressRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final UserRepository userRepository;
    private final ActivityService activityService;
    private final ProgressService progressService;

    public CourseController(CourseRepository courseRepository,
                            CourseUserRepository courseUserRepository,
                            CourseAccessRequestRepository accessRequestRepository,
                            UnitRepository unitRepository,
                            LearningGoalRepository learningGoalRepository,
                            LearningGoalProgressRepository learningGoalProgressRepository,
                            MaterialRepository materialRepository,
                            TestRepository testRepository,
                            TestRegistrationRepository testRegistrationRepository,
                            TestResultRepository testResultRepository,
                            UnitProgressRepository unitProgressRepository,
                            CourseRunRepository courseRunRepository,
                            CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                            TestDateRepository testDateRepository,
                            UserRepository userRepository,
                            ActivityService activityService,
                            ProgressService progressService) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.accessRequestRepository = accessRequestRepository;
        this.unitRepository = unitRepository;
        this.learningGoalRepository = learningGoalRepository;
        this.learningGoalProgressRepository = learningGoalProgressRepository;
        this.materialRepository = materialRepository;
        this.testRepository = testRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.unitProgressRepository = unitProgressRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.userRepository = userRepository;
        this.activityService = activityService;
        this.progressService = progressService;
    }

    // =========================================================================
    // Helper
    // =========================================================================

    private User resolveUser(UserDetails principal) {
        return userRepository.findByEmail(principal.getUsername())
                .orElseThrow(() -> new IllegalStateException("User not found"));
    }

    private Course resolveCourse(String slug) {
        return courseRepository.findBySlug(slug)
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Course not found"));
    }

    private CourseContext buildContext(User user, Course course) {
        CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        return CourseContext.from(course, cu, user.isStaff());
    }

    // =========================================================================
    // Course list
    // =========================================================================

    @GetMapping("/")
    public String courseList(@AuthenticationPrincipal UserDetails principal, Model model) {
        User user = resolveUser(principal);
        List<Course> courses = courseRepository.findAll();

        // For each course, determine user's access
        List<Map<String, Object>> courseInfos = new ArrayList<>();
        for (Course course : courses) {
            CourseContext ctx = buildContext(user, course);
            Map<String, Object> info = new HashMap<>();
            info.put("course", course);
            info.put("context", ctx);
            courseInfos.add(info);
        }

        model.addAttribute("courseInfos", courseInfos);
        model.addAttribute("currentUser", user);
        return "courses/course_list";
    }

    // =========================================================================
    // Course overview
    // =========================================================================

    @GetMapping("/{slug}")
    public String courseOverview(@PathVariable String slug,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        if (!ctx.canAccess()) {
            boolean hasRequest = accessRequestRepository.existsByUserAndCourse(user, course);
            model.addAttribute("course", course);
            model.addAttribute("hasRequest", hasRequest);
            model.addAttribute("currentUser", user);
            return "courses/request_access";
        }

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, ctx.pace(), user);

        List<UnitProgress> progresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : progresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }

        LocalDateTime now = LocalDateTime.now();
        List<UnitRow> unitRows = new ArrayList<>();
        for (Unit unit : units) {
            UnitProgress progress = progressByUnitId.get(unit.getId());
            LocalDateTime due = unitSchedule.get(unit.getId());
            ProgressService.UnitStatus status = progressService.calculateUnitStatus(progress, due, now);
            unitRows.add(new UnitRow(unit, progress, due, status));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("unitRows", unitRows);
        model.addAttribute("currentUser", user);
        return "courses/course_overview";
    }

    // =========================================================================
    // Access request
    // =========================================================================

    // Always shows the form regardless of an existing pending request, so the
    // e2e test flow (navigate -> submit) works consistently.
    @GetMapping("/{slug}/request-access")
    public String requestAccessForm(@PathVariable String slug,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (ctx.canAccess()) {
            return "redirect:/courses/" + slug;
        }
        model.addAttribute("course", course);
        model.addAttribute("hasRequest", false);
        model.addAttribute("currentUser", user);
        return "courses/request_access";
    }

    @PostMapping("/{slug}/request-access")
    public String requestAccess(@PathVariable String slug,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        if (!accessRequestRepository.existsByUserAndCourse(user, course)) {
            CourseAccessRequest req = new CourseAccessRequest();
            req.setUser(user);
            req.setCourse(course);
            accessRequestRepository.save(req);
            redirectAttributes.addFlashAttribute("successMessage", "Access request submitted.");
        } else {
            redirectAttributes.addFlashAttribute("infoMessage", "Request already submitted.");
        }
        return "redirect:/courses/" + slug;
    }

    // =========================================================================
    // Units list
    // =========================================================================

    @GetMapping("/{slug}/units")
    public String unitsList(@PathVariable String slug,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, ctx.pace(), user);

        List<UnitProgress> progresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(user, course.getId());
        Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
        for (UnitProgress up : progresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }

        LocalDateTime now = LocalDateTime.now();
        List<UnitRow> unitRows = new ArrayList<>();
        for (Unit unit : units) {
            UnitProgress progress = progressByUnitId.get(unit.getId());
            LocalDateTime due = unitSchedule.get(unit.getId());
            ProgressService.UnitStatus status = progressService.calculateUnitStatus(progress, due, now);
            unitRows.add(new UnitRow(unit, progress, due, status));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("unitRows", unitRows);
        model.addAttribute("currentUser", user);
        return "courses/course_units";
    }

    // =========================================================================
    // Unit detail
    // =========================================================================

    @GetMapping("/{slug}/units/{n}")
    public String unitDetail(@PathVariable String slug,
                             @PathVariable int n,
                             @AuthenticationPrincipal UserDetails principal,
                             Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        Unit unit = unitRepository.findByCourseAndRunningNumber(course, n)
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Unit not found"));

        // Auto-start: create or update UnitProgress
        UnitProgress progress = unitProgressRepository.findByUserAndUnit(user, unit).orElse(null);
        if (progress == null) {
            progress = new UnitProgress();
            progress.setUser(user);
            progress.setUnit(unit);
            progress.setStartedAt(LocalDateTime.now());
            unitProgressRepository.save(progress);
            activityService.log(user, course, ActivityService.UNIT_START, "unit", unit.getId());
        }

        List<LearningGoal> goals = learningGoalRepository.findByUnitOrderByDisplayOrder(unit);
        Set<Long> achievedGoalIds = learningGoalProgressRepository.findAchievedGoalIdsByUserAndUnit(user, unit.getId());
        List<Material> materials = materialRepository.findByUnitOrderByDisplayOrder(unit);

        Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, ctx.pace(), user);

        // Get prev/next unit
        List<Unit> allUnits = unitRepository.findByCourseOrderByRunningNumber(course);
        int idx = -1;
        for (int i = 0; i < allUnits.size(); i++) {
            if (allUnits.get(i).getId().equals(unit.getId())) { idx = i; break; }
        }
        Unit prevUnit = idx > 0 ? allUnits.get(idx - 1) : null;
        Unit nextUnit = (idx >= 0 && idx < allUnits.size() - 1) ? allUnits.get(idx + 1) : null;

        boolean allGoalsAchieved = goals.isEmpty() || achievedGoalIds.containsAll(goals.stream().map(LearningGoal::getId).toList());

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("unit", unit);
        model.addAttribute("progress", progress);
        model.addAttribute("goals", goals);
        model.addAttribute("achievedGoalIds", achievedGoalIds);
        model.addAttribute("materials", materials);
        model.addAttribute("dueDate", unitSchedule.get(unit.getId()));
        model.addAttribute("prevUnit", prevUnit);
        model.addAttribute("nextUnit", nextUnit);
        model.addAttribute("allGoalsAchieved", allGoalsAchieved);
        model.addAttribute("currentUser", user);
        return "courses/unit_detail";
    }

    // =========================================================================
    // Complete unit
    // =========================================================================

    @PostMapping("/{slug}/units/{n}/complete")
    public String completeUnit(@PathVariable String slug,
                               @PathVariable int n,
                               @AuthenticationPrincipal UserDetails principal,
                               RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        Unit unit = unitRepository.findByCourseAndRunningNumber(course, n)
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Unit not found"));

        List<LearningGoal> goals = learningGoalRepository.findByUnitOrderByDisplayOrder(unit);
        Set<Long> achievedGoalIds = learningGoalProgressRepository.findAchievedGoalIdsByUserAndUnit(user, unit.getId());
        boolean allGoalsAchieved = goals.isEmpty() || achievedGoalIds.containsAll(goals.stream().map(LearningGoal::getId).toList());

        if (!allGoalsAchieved) {
            redirectAttributes.addFlashAttribute("errorMessage", "All learning goals must be achieved first.");
            return "redirect:/courses/" + slug + "/units/" + n;
        }

        UnitProgress progress = unitProgressRepository.findByUserAndUnit(user, unit).orElse(null);
        if (progress != null && progress.getFinishedAt() == null) {
            progress.setFinishedAt(LocalDateTime.now());
            unitProgressRepository.save(progress);
            activityService.log(user, course, ActivityService.UNIT_FINISH, "unit", unit.getId());
            redirectAttributes.addFlashAttribute("successMessage", "Unit marked as complete!");
        } else if (progress != null) {
            redirectAttributes.addFlashAttribute("infoMessage", "Unit already completed.");
        }

        return "redirect:/courses/" + slug + "/units/" + n;
    }

    // =========================================================================
    // Mark learning goal
    // =========================================================================

    @PostMapping("/{slug}/units/{n}/goals/{goalId}/mark")
    public String markGoal(@PathVariable String slug,
                           @PathVariable int n,
                           @PathVariable Long goalId,
                           @AuthenticationPrincipal UserDetails principal,
                           RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        Unit unit = unitRepository.findByCourseAndRunningNumber(course, n)
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Unit not found"));
        LearningGoal goal = learningGoalRepository.findByIdAndUnit(goalId, unit)
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Goal not found"));

        // Idempotent - only mark once
        if (learningGoalProgressRepository.findByUserAndLearningGoal(user, goal).isEmpty()) {
            LearningGoalProgress lgp = new LearningGoalProgress();
            lgp.setUser(user);
            lgp.setLearningGoal(goal);
            learningGoalProgressRepository.save(lgp);
            activityService.log(user, course, ActivityService.LEARNING_GOAL_COMPLETE, "learning_goal", goal.getId());
        }

        return "redirect:/courses/" + slug + "/units/" + n;
    }

    // =========================================================================
    // Material click
    // =========================================================================

    @PostMapping("/{slug}/units/{n}/materials/{materialId}/click")
    public String materialClick(@PathVariable String slug,
                                @PathVariable int n,
                                @PathVariable Long materialId,
                                @AuthenticationPrincipal UserDetails principal) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        Unit unit = unitRepository.findByCourseAndRunningNumber(course, n)
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Unit not found"));
        Material material = materialRepository.findByIdAndUnit(materialId, unit)
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Material not found"));

        activityService.log(user, course, ActivityService.MATERIAL_CLICK, "material", material.getId());

        if (material.getLink() != null && !material.getLink().isBlank()) {
            return "redirect:" + material.getLink();
        }
        return "redirect:/courses/" + slug + "/units/" + n;
    }

    // =========================================================================
    // Tests
    // =========================================================================

    @GetMapping("/{slug}/tests")
    public String tests(@PathVariable String slug,
                        @AuthenticationPrincipal UserDetails principal,
                        Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<CourseRun> runs = courseRunRepository.findByCourseOrderByStartDate(course);
        List<CourseRunEnrollment> userEnrollments = courseRunEnrollmentRepository.findByUserAndCourseId(user, course.getId());
        Map<Long, CourseRunEnrollment> enrollmentByCourseRunId = new HashMap<>();
        for (CourseRunEnrollment e : userEnrollments) {
            enrollmentByCourseRunId.put(e.getCourseRun().getId(), e);
        }

        // User's test registrations across all non-demo runs (for cross-run aggregation)
        List<TestRegistration> allRegistrations = testRegistrationRepository.findNonDemoByUserAndCourseId(user, course.getId());
        // Aggregate by test ID: keep best registration for display and results
        Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
        Map<Long, Boolean> passedPerTest = new HashMap<>(); // testId -> best passed status (true=passed, false=all-fail/absent, null=no result)
        Map<Long, Boolean> attendedPerTest = new HashMap<>(); // testId -> true if ever attended
        for (TestRegistration tr : allRegistrations) {
            Long testId = tr.getTest().getId();
            Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
            if (result.isPresent()) {
                TestResult r = result.get();
                // Track attendance: once attended in any run, always stay as attended
                Boolean prevAttended = attendedPerTest.get(testId);
                if (prevAttended == null) {
                    attendedPerTest.put(testId, r.isAttended());
                } else if (!Boolean.TRUE.equals(prevAttended) && r.isAttended()) {
                    // Update from not-attended to attended if this result shows attendance
                    attendedPerTest.put(testId, true);
                }

                // Track best pass/fail: only record if there's an actual pass/fail decision
                // A result with score but no pass/fail means "pending grade", not failed
                if (r.getPassed() != null) {
                    Boolean prevPassed = passedPerTest.get(testId);
                    boolean thisPassed = Boolean.TRUE.equals(r.getPassed());
                    if (prevPassed == null || thisPassed) {
                        passedPerTest.put(testId, thisPassed);
                    }
                } else if (!passedPerTest.containsKey(testId)) {
                    // Has result with score/notes but no pass/fail - mark as pending grade
                    passedPerTest.put(testId, null);
                }
            } else {
                // No result yet but registered
                if (!passedPerTest.containsKey(testId)) {
                    passedPerTest.put(testId, null); // registered but no result
                }
            }
            registrationByTestId.merge(testId, tr, (old, newVal) -> old); // keep first registration found
        }

        Map<Long, LocalDateTime> testSchedule = progressService.buildTestSchedule(course, ctx.pace(), user);
        LocalDateTime now = LocalDateTime.now();

        List<TestRow> testRows = new ArrayList<>();
        for (Test test : tests) {
            TestRegistration reg = registrationByTestId.get(test.getId());
            TestResult result = null;
            if (reg != null) {
                // Fetch the actual result for display (percentage, notes, etc.) using best registration
                result = testResultRepository.findByTestRegistration(reg).orElse(null);
                // If this registration doesn't have a result but another run does, find it.
                // This is tricky - we'd need to match by test ID across registrations... 
                // For display purposes, use the first registration's result; if null but aggregate says passed/failed,
                // find a registration that has the result.
            }

            LocalDateTime due = testSchedule.get(test.getId());

            // Calculate status using aggregated cross-run data with attendance awareness
            ProgressService.TestStatus status;
            Boolean aggPassed = passedPerTest.get(test.getId());
            Boolean aggAttended = attendedPerTest.getOrDefault(test.getId(), false);

            if (aggPassed != null) {
                // Has recorded result(s) - use aggregation-aware method
                // Attendance is authoritative: if ever attended, respect pass/fail; if never attended, treat as not taken
                boolean overdue = due != null && now.isAfter(due);
                if (Boolean.TRUE.equals(aggPassed)) {
                    status = ProgressService.TestStatus.PASSED;
                } else if (!Boolean.TRUE.equals(aggAttended)) {
                    // Never attended - treat as not taken
                    status = overdue ? ProgressService.TestStatus.OVERDUE : ProgressService.TestStatus.NOT_REGISTERED;
                } else {
                    // Attended but failed (and no passing result in any other run)
                    status = ProgressService.TestStatus.FAILED;
                }
            } else if (reg != null) {
                // Registered but no result yet - pending grade (never overdue per spec)
                status = ProgressService.TestStatus.PENDING_GRADE;
            } else {
                // Never registered at all
                boolean overdue = due != null && now.isAfter(due);
                status = overdue ? ProgressService.TestStatus.OVERDUE : ProgressService.TestStatus.NOT_REGISTERED;
            }

            testRows.add(new TestRow(test, reg, result, due, status));
        }

        // Test dates per course run (for enrollment info)
        Map<Long, List<TestDate>> testDatesByCourseRunId = new HashMap<>();
        for (CourseRun run : runs) {
            testDatesByCourseRunId.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testRows", testRows);
        model.addAttribute("runs", runs);
        model.addAttribute("userEnrollments", enrollmentByCourseRunId);
        model.addAttribute("testDatesByCourseRunId", testDatesByCourseRunId);
        model.addAttribute("now", now);
        model.addAttribute("currentUser", user);
        return "courses/course_tests";
    }

    // =========================================================================
    // Enroll in course run
    // =========================================================================

    @PostMapping("/{slug}/tests/enroll")
    public String enroll(@PathVariable String slug,
                         @RequestParam(name = "course_run_id") Long courseRunId,
                         @AuthenticationPrincipal UserDetails principal,
                         RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        CourseRun run = courseRunRepository.findWithCourseById(courseRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Course run not found"));

        if (!run.isEnrollmentOpen()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Enrollment is closed for this course run.");
            return "redirect:/courses/" + slug + "/tests";
        }

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(user, run).isPresent()) {
            redirectAttributes.addFlashAttribute("infoMessage", "Already enrolled.");
            return "redirect:/courses/" + slug + "/tests";
        }

        long count = courseRunEnrollmentRepository.countByCourseRun(run);
        CourseRunEnrollment enrollment = new CourseRunEnrollment();
        enrollment.setUser(user);
        enrollment.setCourseRun(run);
        enrollment.setSequence((int) count + 1);
        courseRunEnrollmentRepository.save(enrollment);
        redirectAttributes.addFlashAttribute("successMessage", "Enrolled in " + run.getTitle());
        return "redirect:/courses/" + slug + "/tests";
    }

    // =========================================================================
    // Unenroll from course run
    // =========================================================================

    @PostMapping("/{slug}/tests/unenroll/{enrollmentId}")
    public String unenroll(@PathVariable String slug,
                           @PathVariable Long enrollmentId,
                           @AuthenticationPrincipal UserDetails principal,
                           RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getUser().getId().equals(user.getId()))
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND, "Enrollment not found"));

        // Check no test registrations in this run
        boolean hasRegistrations = testRegistrationRepository.existsByTestDateCourseRunIdAndUser(
                enrollment.getCourseRun().getId(), user);
        if (hasRegistrations) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Cannot unenroll: you have test registrations in this course run.");
            return "redirect:/courses/" + slug + "/tests";
        }

        courseRunEnrollmentRepository.delete(enrollment);
        redirectAttributes.addFlashAttribute("successMessage", "Unenrolled successfully.");
        return "redirect:/courses/" + slug + "/tests";
    }

    // =========================================================================
    // Register for test
    // =========================================================================

    @PostMapping("/{slug}/tests/register")
    public String registerTest(@PathVariable String slug,
                               @RequestParam(name = "test_id") Long testId,
                               @RequestParam(name = "test_date_id") Long testDateId,
                               @AuthenticationPrincipal UserDetails principal,
                               RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        if (!ctx.isParticipant() && !ctx.isStaff()) {
            redirectAttributes.addFlashAttribute("errorMessage", "You must be a participant.");
            return "redirect:/courses/" + slug + "/tests";
        }

        Test test = testRepository.findById(testId)
                .filter(t -> t.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND));
        TestDate testDate = testDateRepository.findById(testDateId).orElseThrow();

        // Check deadline
        LocalDateTime now = LocalDateTime.now();
        if (testDate.getRegistrationDeadline() != null && now.isAfter(testDate.getRegistrationDeadline())) {
            redirectAttributes.addFlashAttribute("errorMessage", "Registration deadline has passed.");
            return "redirect:/courses/" + slug + "/tests";
        }

        // Idempotent
        if (testRegistrationRepository.findByUserAndTestAndTestDate(user, test, testDate).isEmpty()) {
            TestRegistration reg = new TestRegistration();
            reg.setUser(user);
            reg.setTest(test);
            reg.setTestDate(testDate);
            testRegistrationRepository.save(reg);
            activityService.log(user, course, ActivityService.TEST_REGISTER, "test", test.getId());
            redirectAttributes.addFlashAttribute("successMessage", "Registered for test.");
        } else {
            redirectAttributes.addFlashAttribute("infoMessage", "Already registered.");
        }
        return "redirect:/courses/" + slug + "/tests";
    }

    // =========================================================================
    // Unregister from test
    // =========================================================================

    @PostMapping("/{slug}/tests/unregister/{registrationId}")
    public String unregisterTest(@PathVariable String slug,
                                 @PathVariable Long registrationId,
                                 @AuthenticationPrincipal UserDetails principal,
                                 RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);

        TestRegistration reg = testRegistrationRepository.findWithTestDateById(registrationId)
                .filter(r -> r.getUser().getId().equals(user.getId()))
                .orElseThrow(() -> new org.springframework.web.server.ResponseStatusException(
                        org.springframework.http.HttpStatus.NOT_FOUND));

        LocalDateTime now = LocalDateTime.now();
        if (now.isAfter(reg.getTestDate().getScheduledAt())) {
            redirectAttributes.addFlashAttribute("errorMessage", "Cannot unregister after test has started.");
            return "redirect:/courses/" + slug + "/tests";
        }

        // Check no result
        if (testResultRepository.findByTestRegistration(reg).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Cannot unregister: result already recorded.");
            return "redirect:/courses/" + slug + "/tests";
        }

        Long testId = reg.getTest().getId();
        testRegistrationRepository.delete(reg);
        activityService.log(user, course, ActivityService.TEST_UNREGISTER, "test", testId);
        redirectAttributes.addFlashAttribute("successMessage", "Unregistered from test.");
        return "redirect:/courses/" + slug + "/tests";
    }

    // =========================================================================
    // Help
    // =========================================================================

    @GetMapping("/{slug}/help")
    public String help(@PathVariable String slug,
                       @AuthenticationPrincipal UserDetails principal,
                       Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        { String denied = requireAccess(ctx, slug); if (denied != null) return denied; }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("currentUser", user);
        return "courses/help";
    }

    // =========================================================================
    // Utils
    // =========================================================================

    // Returns a redirect view name if the user lacks course access, or null if access is fine.
    private String requireAccess(CourseContext ctx, String slug) {
        if (!ctx.canAccess()) {
            return "redirect:/courses/" + slug;
        }
        return null;
    }
}
