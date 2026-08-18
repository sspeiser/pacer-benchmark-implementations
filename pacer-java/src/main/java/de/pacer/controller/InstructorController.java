package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import de.pacer.web.CourseContext;
import de.pacer.web.dto.RunForm;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.stereotype.Controller;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.io.PrintWriter;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.*;

@Controller
@RequestMapping("/courses/{slug}/instructor")
public class InstructorController {

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseAccessRequestRepository accessRequestRepository;
    private final UnitRepository unitRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunEnrollmentRepository courseRunEnrollmentRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final UserRepository userRepository;
    private final ProgressService progressService;

    public InstructorController(CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseAccessRequestRepository accessRequestRepository,
                                UnitRepository unitRepository,
                                CourseRunRepository courseRunRepository,
                                CourseRunEnrollmentRepository courseRunEnrollmentRepository,
                                TestDateRepository testDateRepository,
                                TestRegistrationRepository testRegistrationRepository,
                                TestResultRepository testResultRepository,
                                UserRepository userRepository,
                                ProgressService progressService) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.accessRequestRepository = accessRequestRepository;
        this.unitRepository = unitRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunEnrollmentRepository = courseRunEnrollmentRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.userRepository = userRepository;
        this.progressService = progressService;
    }

    // =========================================================================
    // Helpers
    // =========================================================================

    private User resolveUser(UserDetails principal) {
        return userRepository.findByEmail(principal.getUsername())
                .orElseThrow(() -> new IllegalStateException("User not found"));
    }

    private Course resolveCourse(String slug) {
        return courseRepository.findBySlug(slug)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course not found"));
    }

    private CourseContext buildContext(User user, Course course) {
        CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        return CourseContext.from(course, cu, user.isStaff());
    }

    private void requireInstructor(CourseContext ctx) {
        if (!ctx.canInstruct()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Instructor access required");
        }
    }

    // =========================================================================
    // Dashboard
    // =========================================================================

    @GetMapping("")
    public String dashboard(@PathVariable String slug,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        long participantCount = courseUserRepository.findByCourseAndIsParticipantTrue(course).size();
        long pendingRequests = accessRequestRepository.findByCourseOrderByRequestedAt(course).size();
        List<CourseRun> runs = courseRunRepository.findByCourseOrderByStartDate(course);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participantCount", participantCount);
        model.addAttribute("pendingRequests", pendingRequests);
        model.addAttribute("runs", runs);
        model.addAttribute("currentUser", user);
        return "courses/instructor_dashboard";
    }

    // =========================================================================
    // Participant overview
    // =========================================================================

    @GetMapping("/overview")
    public String participantOverview(@PathVariable String slug,
                                      @RequestParam(required = false) String format,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model,
                                      HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("rows", rows);
        model.addAttribute("currentUser", user);
        return "courses/participant_overview";
    }

    // =========================================================================
    // Access requests
    // =========================================================================

    @GetMapping("/requests")
    public String listRequests(@PathVariable String slug,
                               @AuthenticationPrincipal UserDetails principal,
                               Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseAccessRequest> requests = accessRequestRepository.findByCourseOrderByRequestedAt(course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("requests", requests);
        model.addAttribute("currentUser", user);
        return "courses/manage_access_requests";
    }

    @PostMapping("/requests/{id}/approve")
    public String approveRequest(@PathVariable String slug,
                                 @PathVariable Long id,
                                 @RequestParam(defaultValue = "normal") String pace,
                                 @AuthenticationPrincipal UserDetails principal,
                                 RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Create or update CourseUser
        CourseUser cu = courseUserRepository.findByUserAndCourse(req.getUser(), course)
                .orElse(new CourseUser());
        cu.setUser(req.getUser());
        cu.setCourse(course);
        cu.setParticipant(true);
        cu.setPace(pace);
        courseUserRepository.save(cu);

        accessRequestRepository.delete(req);
        redirectAttributes.addFlashAttribute("successMessage",
                "Approved: " + req.getUser().getDisplayName());
        return "redirect:/courses/" + slug + "/instructor/requests";
    }

    @PostMapping("/requests/{id}/reject")
    public String rejectRequest(@PathVariable String slug,
                                @PathVariable Long id,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        accessRequestRepository.delete(req);
        redirectAttributes.addFlashAttribute("successMessage", "Request rejected.");
        return "redirect:/courses/" + slug + "/instructor/requests";
    }

    // =========================================================================
    // Participants management
    // =========================================================================

    @GetMapping("/participants")
    public String listParticipants(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participants", participants);
        model.addAttribute("currentUser", user);
        return "courses/manage_participants";
    }

    @PostMapping("/participants/{id}/remove")
    public String removeParticipant(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseUser cu = courseUserRepository.findById(id)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (cu.isInstructor()) {
            cu.setParticipant(false);
            courseUserRepository.save(cu);
        } else {
            courseUserRepository.delete(cu);
        }
        redirectAttributes.addFlashAttribute("successMessage", "Participant removed.");
        return "redirect:/courses/" + slug + "/instructor/participants";
    }

    @PostMapping("/participants/{id}/change-pace")
    public String changeParticipantPace(@PathVariable String slug,
                                        @PathVariable Long id,
                                        @RequestParam String pace,
                                        @AuthenticationPrincipal UserDetails principal,
                                        RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseUser cu = courseUserRepository.findById(id)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        cu.setPace(pace);
        courseUserRepository.save(cu);
        redirectAttributes.addFlashAttribute("successMessage", "Pace updated.");
        return "redirect:/courses/" + slug + "/instructor/participants";
    }

    // =========================================================================
    // Course runs
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(name = "status", defaultValue = "all") String statusFilter,
                                 @RequestParam(name = "scope", defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseOrderByStartDate(course));

        // Default: every run of the course — every status, every instructor.
        String filter = statusFilter == null ? "all" : statusFilter.trim().toLowerCase(Locale.ROOT);
        if (!"all".equals(filter)) {
            runs.removeIf(r -> !filter.equals(normalizedRunStatus(r)));
        }
        if (scope != null && "my".equals(scope.trim().toLowerCase(Locale.ROOT))) {
            runs.removeIf(r -> !user.getId().equals(r.getInstructorId()));
        }

        // Semester descending (unset last), then study program, then course level
        // ascending (unset last); id keeps ties deterministic.
        Comparator<CourseRun> bySemester = Comparator.comparing(
                (CourseRun r) -> trimToNull(r.getSemester()),
                Comparator.<String>nullsLast(Comparator.reverseOrder()));
        Comparator<CourseRun> byProgram = Comparator.comparing(
                (CourseRun r) -> trimToNull(r.getStudyProgram()),
                Comparator.<String>nullsLast(Comparator.naturalOrder()));
        Comparator<CourseRun> byLevel = Comparator.comparing(
                (CourseRun r) -> trimToNull(r.getCourseLevel()),
                Comparator.<String>nullsLast(Comparator.naturalOrder()));
        runs.sort(bySemester.thenComparing(byProgram).thenComparing(byLevel).thenComparing(CourseRun::getId));

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        Set<Long> instructorIds = new LinkedHashSet<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            if (run.getInstructorId() != null) {
                instructorIds.add(run.getInstructorId());
            }
        }
        Map<Long, User> userById = new HashMap<>();
        if (!instructorIds.isEmpty()) {
            for (User candidate : userRepository.findAllById(instructorIds)) {
                userById.put(candidate.getId(), candidate);
            }
        }
        // Keyed by run id (the template looks it up with run.id).
        Map<Long, String> instructorNames = new HashMap<>();
        for (CourseRun run : runs) {
            if (run.getInstructorId() != null) {
                User instructor = userById.get(run.getInstructorId());
                if (instructor != null) {
                    instructorNames.put(run.getId(), instructor.getUsername());
                }
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("instructorNames", instructorNames);
        model.addAttribute("statusFilter", filter);
        model.addAttribute("scope", scope == null ? "all" : scope.trim().toLowerCase(Locale.ROOT));
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    @GetMapping("/courseruns/new")
    public String newRunForm(@PathVariable String slug,
                             @AuthenticationPrincipal UserDetails principal,
                             Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("heading", "Create course run");
        model.addAttribute("mode", "new");
        model.addAttribute("form", new RunForm());
        model.addAttribute("candidates", instructorCandidates(course));
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new")
    public String createRun(@PathVariable String slug,
                            @RequestParam(name = "title", required = false) String title,
                            @RequestParam(name = "semester", required = false) String semester,
                            @RequestParam(name = "study_program", required = false) String studyProgram,
                            @RequestParam(name = "course_level", required = false) String courseLevel,
                            @RequestParam(name = "instructor", required = false) Long instructorId,
                            @RequestParam(name = "status", required = false) String status,
                            @RequestParam(name = "start_date", required = false) String startDate,
                            @RequestParam(name = "end_date", required = false) String endDate,
                            @RequestParam(name = "weeks", required = false) Integer weeks,
                            @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                            @RequestParam(name = "test_date_count", required = false) Integer testDateCount,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        RunForm form = buildRunForm(title, semester, studyProgram, courseLevel, instructorId,
                status, startDate, endDate, weeks, excludedWeeks, testDateCount);

        String error = validateRunForm(form);
        if (error != null) {
            addRunFormModel(model, ctx, course, user, "Create course run", "new", null, form);
            model.addAttribute("errorMessage", error);
            return "courses/course_run_form";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        applyRunForm(run, form);
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping("/courseruns/{id}/edit")
    public String editRunForm(@PathVariable String slug,
                              @PathVariable Long id,
                              @AuthenticationPrincipal UserDetails principal,
                              Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = findRunForCourse(id, course);
        RunForm form = formFromRun(run);

        addRunFormModel(model, ctx, course, user, "Edit course run", "edit", run, form);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String updateRun(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam(name = "title", required = false) String title,
                            @RequestParam(name = "semester", required = false) String semester,
                            @RequestParam(name = "study_program", required = false) String studyProgram,
                            @RequestParam(name = "course_level", required = false) String courseLevel,
                            @RequestParam(name = "instructor", required = false) Long instructorId,
                            @RequestParam(name = "status", required = false) String status,
                            @RequestParam(name = "start_date", required = false) String startDate,
                            @RequestParam(name = "end_date", required = false) String endDate,
                            @RequestParam(name = "weeks", required = false) Integer weeks,
                            @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                            @RequestParam(name = "test_date_count", required = false) Integer testDateCount,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = findRunForCourse(id, course);
        RunForm form = buildRunForm(title, semester, studyProgram, courseLevel, instructorId,
                status, startDate, endDate, weeks, excludedWeeks, testDateCount);

        String error = validateRunForm(form);
        if (error != null) {
            addRunFormModel(model, ctx, course, user, "Edit course run", "edit", run, form);
            model.addAttribute("errorMessage", error);
            return "courses/course_run_form";
        }

        applyRunForm(run, form);
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping("/courseruns/{id}/testdates")
    public String runTestDates(@PathVariable String slug,
                               @PathVariable Long id,
                               @AuthenticationPrincipal UserDetails principal,
                               Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = findRunForCourse(id, course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        Map<Long, Integer> registrationCounts = new HashMap<>();
        for (TestDate td : testDates) {
            registrationCounts.put(td.getId(), testRegistrationRepository.findByTestDateWithDetails(td).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("currentUser", user);
        return "courses/course_run_test_dates";
    }

    @GetMapping("/courseruns/{id}/schedule")
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
    }

    // =========================================================================
    // Test date creation
    // =========================================================================

    @GetMapping("/courseruns/{id}/create-test-dates")
    public String createTestDatesForm(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("currentUser", user);
        return "courses/create_test_dates";
    }

    @PostMapping("/courseruns/{id}/create-test-dates")
    @Transactional
    public String createTestDates(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam(name = "first_date") String firstDate,
                                  @RequestParam(name = "first_time") String firstTime,
                                  @RequestParam(name = "interval", defaultValue = "2") int intervalWeeks,
                                  @RequestParam(name = "number_of_tests", required = false) Integer numberOfTests,
                                  @RequestParam(name = "skip_dates", required = false) String skipDates,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Parse skip dates
        Set<LocalDate> skipSet = new HashSet<>();
        if (skipDates != null && !skipDates.isBlank()) {
            for (String s : skipDates.split("[,\\n]")) {
                String trimmed = s.trim();
                if (!trimmed.isEmpty()) {
                    try {
                        skipSet.add(LocalDate.parse(trimmed));
                    } catch (Exception ignored) {}
                }
            }
        }

        LocalDate date = LocalDate.parse(firstDate);
        LocalTime time = LocalTime.parse(firstTime);
        int count = (numberOfTests != null && numberOfTests > 0) ? numberOfTests : run.getTestDateCount();

        // Delete existing test dates
        testDateRepository.deleteByCourseRun(run);

        List<TestDate> created = new ArrayList<>();
        int generated = 0;
        LocalDate current = date;
        while (generated < count) {
            if (!skipSet.contains(current)) {
                TestDate td = new TestDate();
                td.setCourseRun(run);
                td.setScheduledAt(LocalDateTime.of(current, time));
                // Registration deadline: midnight before the test
                td.setRegistrationDeadline(LocalDateTime.of(current.minusDays(1), LocalTime.of(23, 59, 59)));
                testDateRepository.save(td);
                generated++;
            }
            current = current.plusWeeks(intervalWeeks);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    // =========================================================================
    // Export test date registrations
    // =========================================================================

    @GetMapping("/test-dates/{id}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long id,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + id + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Registered At");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            writer.printf("%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt));
        }
    }

    // =========================================================================
    // Record test results
    // =========================================================================

    @GetMapping("/test-dates/{id}/results")
    public String testResultsForm(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/test-dates/{id}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        List<String> scoreErrors = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            String scoreStr = params.get(prefix + "points");
            if (scoreStr != null && !scoreStr.isBlank()) {
                Double percentage = null;
                try {
                    percentage = Double.parseDouble(scoreStr.trim());
                } catch (NumberFormatException ignored) {}
                if (percentage == null || Double.isNaN(percentage) || Double.isInfinite(percentage)
                        || percentage < 0 || percentage > 100) {
                    scoreErrors.add(scoreStr.trim() + " is not a valid score for " + reg.getUser().getDisplayName() +
                            ": scores must be a percentage between 0 and 100. The score was not saved.");
                } else {
                    result.setPercentage(percentage);
                }
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
        }

        if (!scoreErrors.isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage", String.join(" ", scoreErrors));
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Course run form helpers
    // =========================================================================

    private CourseRun findRunForCourse(Long id, Course course) {
        return courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    private void addRunFormModel(Model model, CourseContext ctx, Course course, User user,
                                 String heading, String mode, CourseRun run, RunForm form) {
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("heading", heading);
        model.addAttribute("mode", mode);
        if (run != null) {
            model.addAttribute("run", run);
        }
        model.addAttribute("form", form);
        // The run's currently assigned instructor must always be an option.
        List<User> candidates = instructorCandidates(course);
        if (form.getInstructorId() != null
                && candidates.stream().noneMatch(c -> c.getId().equals(form.getInstructorId()))) {
            userRepository.findById(form.getInstructorId())
                    .ifPresent(candidates::add);
        }
        model.addAttribute("candidates", candidates);
        model.addAttribute("currentUser", user);
    }

    // Every staff user of the application together with every instructor of the
    // course, de-duplicated and sorted by username.
    private List<User> instructorCandidates(Course course) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) {
                byId.put(u.getId(), u);
            }
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            User u = cu.getUser();
            if (u != null) {
                byId.putIfAbsent(u.getId(), u);
            }
        }
        List<User> candidates = new ArrayList<>(byId.values());
        candidates.sort(Comparator.comparing(User::getUsername,
                Comparator.nullsLast(Comparator.naturalOrder())));
        return candidates;
    }

    private RunForm buildRunForm(String title, String semester, String studyProgram, String courseLevel,
                                 Long instructorId, String status, String startDate, String endDate,
                                 Integer weeks, String excludedWeeks, Integer testDateCount) {
        RunForm form = new RunForm();
        form.setTitle(trimToNull(title));
        form.setSemester(trimToNull(semester));
        form.setStudyProgram(trimToNull(studyProgram));
        form.setCourseLevel(trimToNull(courseLevel));
        form.setInstructorId(instructorId);
        form.setStatus(normalizeStatus(status));
        form.setStartDate(parseIsoDate(startDate));
        form.setEndDate(parseIsoDate(endDate));
        form.setWeeks(weeks == null || weeks < 1 ? 12 : weeks);
        form.setExcludedWeeks(excludedWeeks == null ? "" : excludedWeeks.trim());
        form.setTestDateCount(testDateCount == null || testDateCount < 1 ? 6 : testDateCount);
        return form;
    }

    private RunForm formFromRun(CourseRun run) {
        RunForm form = new RunForm();
        form.setTitle(run.getTitle());
        form.setSemester(run.getSemester());
        form.setStudyProgram(run.getStudyProgram());
        form.setCourseLevel(run.getCourseLevel());
        form.setInstructorId(run.getInstructorId());
        form.setStatus(run.getStatus() == null ? "active" : run.getStatus());
        form.setStartDate(run.getStartDate());
        form.setEndDate(run.getEndDate());
        form.setWeeks(run.getWeeks());
        form.setExcludedWeeks(excludedWeeksCsv(run.getExcludedWeeks()));
        form.setTestDateCount(run.getTestDateCount());
        return form;
    }

    // A semester that is present must look like 2026-WS or 2026-SS — except for
    // Demo runs, which are exempt and may carry any semester. A blank semester
    // is a run simply missing that identity attribute ("Needs review").
    private String validateRunForm(RunForm form) {
        if (form.getTitle() == null) {
            return "Title is required.";
        }
        if (form.getStartDate() == null) {
            return "Start date is required.";
        }
        if (form.getEndDate() == null) {
            return "End date is required.";
        }
        String semester = form.getSemester() == null ? "" : form.getSemester();
        boolean demo = "demo".equals(form.getStatus());
        if (!demo && !semester.isEmpty() && !semester.matches("\\d{4}-(SS|WS)")) {
            return "Semester must look like 2026-WS or 2026-SS.";
        }
        return null;
    }

    private void applyRunForm(CourseRun run, RunForm form) {
        run.setTitle(form.getTitle());
        run.setSemester(form.getSemester());
        run.setStudyProgram(form.getStudyProgram());
        run.setCourseLevel(form.getCourseLevel());
        run.setInstructorId(form.getInstructorId());
        run.setStatus(form.getStatus());
        run.setStartDate(form.getStartDate());
        run.setEndDate(form.getEndDate());
        run.setWeeks(form.getWeeks());
        run.setExcludedWeeks(excludedWeeksJson(form.getExcludedWeeks()));
        run.setTestDateCount(form.getTestDateCount());
    }

    private String normalizedRunStatus(CourseRun run) {
        return run.getStatus() == null ? "" : run.getStatus().trim().toLowerCase(Locale.ROOT);
    }

    private String normalizeStatus(String status) {
        if (status == null) {
            return "active";
        }
        String normalized = status.trim().toLowerCase(Locale.ROOT);
        return switch (normalized) {
            case "active", "completed", "demo" -> normalized;
            default -> "active";
        };
    }

    private String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private LocalDate parseIsoDate(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        try {
            return LocalDate.parse(value.trim());
        } catch (DateTimeParseException e) {
            return null;
        }
    }

    // "2, 5" (or "2;5") -> "[2,5]" as stored on the run; blank input -> "[]".
    private String excludedWeeksJson(String input) {
        List<Integer> weeks = new ArrayList<>();
        if (input != null) {
            for (String part : input.split("[,;\\s]+")) {
                if (part.isEmpty()) {
                    continue;
                }
                try {
                    weeks.add(Integer.parseInt(part.trim()));
                } catch (NumberFormatException ignored) {
                    // Non-numeric fragments are not week numbers; drop them.
                }
            }
        }
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < weeks.size(); i++) {
            if (i > 0) {
                sb.append(",");
            }
            sb.append(weeks.get(i));
        }
        return sb.append("]").toString();
    }

    // "[2,5]" (or "2,5") -> "2,5" for the form's free-text input.
    private String excludedWeeksCsv(String stored) {
        if (stored == null || stored.isBlank()) {
            return "";
        }
        String cleaned = stored.trim();
        if (cleaned.startsWith("[")) {
            cleaned = cleaned.substring(1);
        }
        if (cleaned.endsWith("]")) {
            cleaned = cleaned.substring(0, cleaned.length() - 1);
        }
        cleaned = cleaned.replace(",", " ").trim();
        return cleaned;
    }
}
