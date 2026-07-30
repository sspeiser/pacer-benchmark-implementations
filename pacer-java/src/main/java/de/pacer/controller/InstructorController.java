package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import de.pacer.web.CourseContext;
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
import java.util.*;
import java.util.regex.Pattern;

@Controller
@RequestMapping("/courses/{slug}/instructor")
public class InstructorController {

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");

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

    private List<User> instructorCandidates(Course course, User currentUser) {
        // Staff users
        List<User> staff = userRepository.findStaffUsers();
        // Course instructors
        List<CourseUser> courseInstructors = courseUserRepository.findInstructorsByCourse(course);
        Map<Long, User> merged = new LinkedHashMap<>();
        for (User u : staff) {
            if (!merged.containsKey(u.getId())) {
                merged.put(u.getId(), u);
            }
        }
        for (CourseUser cu : courseInstructors) {
            if (!merged.containsKey(cu.getUser().getId())) {
                merged.put(cu.getUser().getId(), cu.getUser());
            }
        }
        // Add current user if not present
        if (!merged.containsKey(currentUser.getId())) {
            merged.put(currentUser.getId(), currentUser);
        }
        return new ArrayList<>(merged.values());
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

        CourseUser cu = courseUserRepository.findByUserAndCourse(req.getUser(), course)
                .orElse(new CourseUser());
        cu.setUser(req.getUser());
        cu.setCourse(course);
        cu.setParticipant(true);
        cu.setPace(pace);
        courseUserRepository.save(cu);

        accessRequestRepository.delete(req);
        redirectAttributes.addFlashAttribute("successMessage", "Approved: " + req.getUser().getDisplayName());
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
    // Course runs list
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false) String status,
                                 @RequestParam(required = false) String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        boolean showAllRuns = !"my_runs".equals(scope);
        List<CourseRun> runs;
        if (status != null && !status.isEmpty()) {
            runs = courseRunRepository.findByCourseAndStatusAndInstructorOrShowAll(course, status, user, showAllRuns);
        } else {
            runs = courseRunRepository.findByCourseAndInstructorOrShowAll(course, user, showAllRuns);
        }

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
        }

        Map<Long, List<TestDate>> testDatesByCourseRunId = new HashMap<>();
        for (CourseRun run : runs) {
            testDatesByCourseRunId.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDatesByCourseRunId", testDatesByCourseRunId);
        model.addAttribute("currentUser", user);
        model.addAttribute("filterStatus", status != null ? status : "");
        model.addAttribute("filterScope", scope != null ? scope : "");
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs - Create form
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String newCourseRun(@PathVariable String slug,
                               @AuthenticationPrincipal UserDetails principal,
                               Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRunForm form = new CourseRunForm();
        form.setStudyProgram("BIF");
        form.setCourseLevel("PRO-1");
        form.setStatus("active");
        form.setWeeks(12);
        form.setTestDateCount(6);

        List<User> candidates = instructorCandidates(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("form", form);
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("currentUser", user);
        return "courses/create_courserun";
    }

    // =========================================================================
    // Course runs - Create action
    // =========================================================================

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @ModelAttribute CourseRunForm form,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        Map<String, String> errors = new HashMap<>();

        // Validate semester format unless status is Demo
        if (!"demo".equalsIgnoreCase(form.getStatus())) {
            String semester = form.getSemester();
            if (semester == null || !SEMESTER_PATTERN.matcher(semester).matches()) {
                errors.put("semester", "Semester must look like 2026-WS or 2026-SS.");
            }
        }

        // Validate study program and course level values
        if (!Arrays.asList("BIF", "BWI").contains(form.getStudyProgram())) {
            errors.put("studyProgram", "Invalid study program.");
        }
        if (!Arrays.asList("PRO-1", "PRO-2").contains(form.getCourseLevel())) {
            errors.put("courseLevel", "Invalid course level.");
        }

        if (!errors.isEmpty()) {
            List<User> candidates = instructorCandidates(course, user);
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("form", form);
            model.addAttribute("fieldErrors", errors);
            model.addAttribute("instructorCandidates", candidates);
            model.addAttribute("currentUser", user);
            return "courses/create_courserun";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(form.getTitle());
        run.setSemester(form.getSemester());
        run.setStudyProgram(form.getStudyProgram());
        run.setCourseLevel(form.getCourseLevel());
        if (form.getInstructorId() != null && !form.getInstructorId().isBlank()) {
            User instructor = userRepository.findByEmail(form.getInstructorId())
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Instructor not found"));
            run.setInstructor(instructor);
        }
        run.setStatus(form.getStatus());
        run.setStartDate(form.getStartDate());
        run.setEndDate(form.getEndDate());
        run.setWeeks(form.getWeeks());
        run.setExcludedWeeks("[]");
        run.setTestDateCount(form.getTestDateCount());

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course runs - Edit form
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithDetailsById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunForm form = new CourseRunForm();
        form.setTitle(run.getTitle());
        form.setSemester(run.getSemester());
        form.setStudyProgram(run.getStudyProgram());
        form.setCourseLevel(run.getCourseLevel());
        if (run.getInstructor() != null) {
            form.setInstructorId(run.getInstructor().getEmail());
        }
        form.setStatus(run.getStatus());
        form.setStartDate(run.getStartDate());
        form.setEndDate(run.getEndDate());
        form.setWeeks(run.getWeeks());
        form.setTestDateCount(run.getTestDateCount());

        List<User> candidates = instructorCandidates(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("form", form);
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("currentUser", user);
        return "courses/edit_courserun";
    }

    // =========================================================================
    // Course runs - Update action
    // =========================================================================

    @PostMapping("/courseruns/{id}/edit")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @ModelAttribute CourseRunForm form,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithDetailsById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        Map<String, String> errors = new HashMap<>();

        // Validate semester format unless status is Demo
        if (!"demo".equalsIgnoreCase(form.getStatus())) {
            String semester = form.getSemester();
            if (semester == null || !SEMESTER_PATTERN.matcher(semester).matches()) {
                errors.put("semester", "Semester must look like 2026-WS or 2026-SS.");
            }
        }

        // Validate study program and course level values
        if (!Arrays.asList("BIF", "BWI").contains(form.getStudyProgram())) {
            errors.put("studyProgram", "Invalid study program.");
        }
        if (!Arrays.asList("PRO-1", "PRO-2").contains(form.getCourseLevel())) {
            errors.put("courseLevel", "Invalid course level.");
        }

        if (!errors.isEmpty()) {
            List<User> candidates = instructorCandidates(course, user);
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", run);
            model.addAttribute("form", form);
            model.addAttribute("fieldErrors", errors);
            model.addAttribute("instructorCandidates", candidates);
            model.addAttribute("currentUser", user);
            return "courses/edit_courserun";
        }

        run.setTitle(form.getTitle());
        run.setSemester(form.getSemester());
        run.setStudyProgram(form.getStudyProgram());
        run.setCourseLevel(form.getCourseLevel());
        if (form.getInstructorId() != null && !form.getInstructorId().isBlank()) {
            User instructor = userRepository.findByEmail(form.getInstructorId())
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Instructor not found"));
            run.setInstructor(instructor);
        } else {
            run.setInstructor(null);
        }
        run.setStatus(form.getStatus());
        run.setStartDate(form.getStartDate());
        run.setEndDate(form.getEndDate());
        run.setWeeks(form.getWeeks());

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run schedule (existing, now accessed via run's own address)
    // =========================================================================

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
    // Test date generation form (per run)
    // =========================================================================

    @GetMapping("/courseruns/{id}/generate-test-dates")
    public String generateTestDatesForm(@PathVariable String slug,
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
        return "courses/generate_test_dates";
    }

    // =========================================================================
    // Test date generation action (per run)
    // =========================================================================

    @PostMapping("/courseruns/{id}/generate-test-dates")
    @Transactional
    public String generateTestDates(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam LocalDate firstDate,
                                    @RequestParam LocalTime firstTime,
                                    @RequestParam(name = "interval", defaultValue = "2") int intervalWeeks,
                                    @RequestParam(name = "number_of_tests") int numberOfTests,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        int count = (numberOfTests > 0) ? numberOfTests : run.getTestDateCount();

        // Delete existing test dates
        testDateRepository.deleteByCourseRun(run);

        List<TestDate> created = new ArrayList<>();
        int generated = 0;
        LocalDate current = firstDate;
        while (generated < count) {
            TestDate td = new TestDate();
            td.setCourseRun(run);
            td.setScheduledAt(LocalDateTime.of(current, firstTime));
            // Registration deadline: midnight before the test
            td.setRegistrationDeadline(LocalDateTime.of(current.minusDays(1), LocalTime.of(23, 59, 59)));
            testDateRepository.save(td);
            created.add(td);
            generated++;
            current = current.plusWeeks(intervalWeeks);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/schedule";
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

            String percentageStr = params.get(prefix + "percentage");
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double pct = Double.parseDouble(percentageStr.trim());
                    if (pct < 0 || pct > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage", "Percentage for " + reg.getUser().getDisplayName() + " must be between 0 and 100.");
                        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                    }
                    result.setPercentage(pct);
                } catch (NumberFormatException ignored) {
                    redirectAttributes.addFlashAttribute("errorMessage", "Invalid percentage value for " + reg.getUser().getDisplayName() + ".");
                    return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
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

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // DTO / Form backing class for course run create/edit
    // =========================================================================

    public static class CourseRunForm {
        private String title;
        private String semester;
        private String studyProgram;
        private String courseLevel;
        private String instructorId;
        private String status = "active";
        private LocalDate startDate;
        private LocalDate endDate;
        private int weeks = 12;
        private int testDateCount = 6;

        public String getTitle() { return title; }
        public void setTitle(String title) { this.title = title; }

        public String getSemester() { return semester; }
        public void setSemester(String semester) { this.semester = semester; }

        public String getStudyProgram() { return studyProgram; }
        public void setStudyProgram(String studyProgram) { this.studyProgram = studyProgram; }

        public String getCourseLevel() { return courseLevel; }
        public void setCourseLevel(String courseLevel) { this.courseLevel = courseLevel; }

        public String getInstructorId() { return instructorId; }
        public void setInstructorId(String instructorId) { this.instructorId = instructorId; }

        public String getStatus() { return status; }
        public void setStatus(String status) { this.status = status; }

        public LocalDate getStartDate() { return startDate; }
        public void setStartDate(LocalDate startDate) { this.startDate = startDate; }

        public LocalDate getEndDate() { return endDate; }
        public void setEndDate(LocalDate endDate) { this.endDate = endDate; }

        public int getWeeks() { return weeks; }
        public void setWeeks(int weeks) { this.weeks = weeks; }

        public int getTestDateCount() { return testDateCount; }
        public void setTestDateCount(int testDateCount) { this.testDateCount = testDateCount; }
    }
}
