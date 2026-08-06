package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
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

    // Collect instructor candidates: course instructors + staff users
    private List<User> collectInstructorCandidates(Course course) {
        Set<Long> seenIds = new HashSet<>();
        List<User> candidates = new ArrayList<>();

        // Course instructors
        List<CourseUser> courseInstructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser cu : courseInstructors) {
            User u = cu.getUser();
            if (!seenIds.contains(u.getId())) {
                seenIds.add(u.getId());
                candidates.add(u);
            }
        }

        // All staff users
        List<User> allUsers = userRepository.findAll();
        for (User u : allUsers) {
            if (u.isStaff() && !seenIds.contains(u.getId())) {
                seenIds.add(u.getId());
                candidates.add(u);
            }
        }

        return candidates;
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
        List<CourseRun> runs = courseRunRepository.findByCourseWithInstructorOrderBySemesterDescStudyProgramAscCourseLevelAsc(course);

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
    // Course runs list (NEW per specification)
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

        Long instructorId = null;
        if ("my-runs".equals(scope)) {
            instructorId = user.getId();
        }

        List<CourseRun> runs;
        String effectiveStatus = (status == null || status.isBlank() || "all".equals(status)) ? null : status;
        if ("my-runs".equals(scope)) {
            runs = courseRunRepository.findByCourseInstructorAndStatus(course, instructorId, effectiveStatus);
        } else {
            runs = courseRunRepository.findByCourseWithInstructorAndStatus(course, effectiveStatus);
        }

        // Enrollments and test dates info per run
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        List<User> instructorCandidates = collectInstructorCandidates(course);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("instructorCandidates", instructorCandidates);
        model.addAttribute("currentUser", user);
        model.addAttribute("pageTitle", "Course runs");
        return "courses/course_runs_list";
    }

    // =========================================================================
    // Create course run form (GET)
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRunForm form = new CourseRunForm();
        form.setInstructor(user.getId());  // Default to current user for new runs; can be cleared on edit

        List<User> instructorCandidates = collectInstructorCandidates(course);
        // Always include the current user in the list
        if (instructorCandidates.stream().noneMatch(u -> u.getId().equals(user.getId()))) {
            instructorCandidates.add(0, user);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("form", form);
        model.addAttribute("instructorCandidates", instructorCandidates);
        model.addAttribute("currentUser", user);
        model.addAttribute("pageTitle", "Create course run");
        return "courses/course_run_form";
    }

    // =========================================================================
    // Edit course run form (GET)
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String editCourseRunForm(@PathVariable String slug,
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

        CourseRunForm form = new CourseRunForm();
        form.setTitle(run.getTitle());
        form.setSemester(run.getSemester());
        form.setStudyProgram(run.getStudyProgram());
        form.setCourseLevel(run.getCourseLevel());
        if (run.getInstructor() != null) {
            form.setInstructor(run.getInstructor().getId());
        } else {
            form.setInstructor(user.getId());
        }
        form.setStatus(run.getStatus());
        form.setStartDate(run.getStartDate() != null ? run.getStartDate().toString() : "");
        form.setEndDate(run.getEndDate() != null ? run.getEndDate().toString() : "");
        form.setWeeks(run.getWeeks());
        form.setTestDateCount(run.getTestDateCount());

        List<User> instructorCandidates = collectInstructorCandidates(course);
        if (instructorCandidates.stream().noneMatch(u -> u.getId().equals(user.getId()))) {
            instructorCandidates.add(0, user);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("form", form);
        model.addAttribute("instructorCandidates", instructorCandidates);
        model.addAttribute("currentUser", user);
        model.addAttribute("pageTitle", "Edit course run");
        return "courses/course_run_form";
    }

    // =========================================================================
    // Create course run (POST)
    // =========================================================================

    @PostMapping("/courseruns")
    public String createCourseRun(@PathVariable String slug,
                                  @ModelAttribute CourseRunForm form,
                                  Model model,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<User> instructorCandidates = collectInstructorCandidates(course);

        // Validate semester format (not for Demo)
        if (!"demo".equals(form.getStatus())) {
            String semesterRegex = "^\\d{4}-(SS|WS)$";
            if (form.getSemester() == null || form.getSemester().isBlank() || !form.getSemester().matches(semesterRegex)) {
                redirectAttributes.addFlashAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                model.addAttribute("form", form);
                model.addAttribute("instructorCandidates", instructorCandidates);
                model.addAttribute("currentUser", user);
                model.addAttribute("pageTitle", "Create course run");
                return "courses/course_run_form";
            }
        }

        // Create the new run
        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(form.getTitle());
        run.setSemester(form.getSemester() != null ? form.getSemester() : "");
        run.setStudyProgram(form.getStudyProgram());
        run.setCourseLevel(form.getCourseLevel());

        // Only set instructor if user selected one (non-null). Otherwise clear it.
        if (form.getInstructor() != null && !form.getInstructor().toString().isEmpty()) {
            User inst = userRepository.findById(form.getInstructor()).orElse(null);
            run.setInstructor(inst != null ? inst : user);
        } else {
            run.setInstructor(null);  // Allow clearing the instructor on create
        }

        run.setStatus(form.getStatus());
        run.setStartDate(LocalDate.parse(form.getStartDate()));
        run.setEndDate(LocalDate.parse(form.getEndDate()));
        run.setWeeks(form.getWeeks());
        run.setTestDateCount(form.getTestDateCount());

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Edit course run (POST)
    // =========================================================================

    @PostMapping("/courseruns/{id}/edit")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @ModelAttribute CourseRunForm form,
                                  Model model,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<User> instructorCandidates = collectInstructorCandidates(course);

        // Validate semester format (not for Demo)
        if (!"demo".equals(form.getStatus())) {
            String semesterRegex = "^\\d{4}-(SS|WS)$";
            if (form.getSemester() == null || form.getSemester().isBlank() || !form.getSemester().matches(semesterRegex)) {
                redirectAttributes.addFlashAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                model.addAttribute("run", run);
                model.addAttribute("form", form);
                model.addAttribute("instructorCandidates", instructorCandidates);
                model.addAttribute("currentUser", user);
                model.addAttribute("pageTitle", "Edit course run");
                return "courses/course_run_form";
            }
        }

        // Update only provided fields (treat null form values as empty)
        // Run title always required and present
        run.setTitle(form.getTitle() != null ? form.getTitle() : run.getTitle());
        run.setSemester(form.getSemester() != null ? form.getSemester() : "");
        run.setStudyProgram(form.getStudyProgram());  // nullable
        run.setCourseLevel(form.getCourseLevel());    // nullable

        // Only set instructor if user selected one (non-null). Otherwise clear it.
        if (form.getInstructor() != null && !form.getInstructor().toString().isEmpty()) {
            User inst = userRepository.findById(form.getInstructor()).orElse(null);
            run.setInstructor(inst != null ? inst : user);
        } else {
            run.setInstructor(null);  // Allow clearing the instructor on edit
        }

        run.setStatus(form.getStatus());
        run.setStartDate(LocalDate.parse(form.getStartDate()));
        run.setEndDate(LocalDate.parse(form.getEndDate()));
        run.setWeeks(form.getWeeks());
        run.setTestDateCount(form.getTestDateCount());

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run schedule (under /courseruns/{id}/schedule/)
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
    // Test date creation form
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
                                  @RequestParam String first_date,
                                  @RequestParam String first_time,
                                  @RequestParam(name = "interval", defaultValue = "2") int intervalWeeks,
                                  @RequestParam(name = "number_of_tests", required = false) Integer numberOfTests,
                                  @RequestParam(required = false) String skipDates,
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

        LocalDate date = LocalDate.parse(first_date);
        LocalTime time = LocalTime.parse(first_time);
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
                td.setRegistrationDeadline(LocalDateTime.of(current.minusDays(1), LocalTime.of(23, 59, 59)));
                testDateRepository.save(td);
                generated++;
            }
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

            String scoreStr = params.get(prefix + "score");
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    double scoreVal = Double.parseDouble(scoreStr.trim());
                    if (scoreVal < 0 || scoreVal > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100. Value '" + scoreStr.trim() + "' was rejected.");
                        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                    }
                    result.setScore(scoreVal);
                } catch (NumberFormatException e) {
                    redirectAttributes.addFlashAttribute("errorMessage",
                            "'" + scoreStr.trim() + "' is not a valid number. Please enter a numeric value.");
                    return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                }
            } else {
                result.setScore(null);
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
    // Form backing class for course run creates / edits
    // =========================================================================

    public static class CourseRunForm {
        private String title;
        private String semester;
        private String studyProgram;
        private String courseLevel;
        private Long instructor;
        private String status = "active";
        private String startDate;
        private String endDate;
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

        public Long getInstructor() { return instructor; }
        public void setInstructor(Long instructor) { this.instructor = instructor; }

        public String getStatus() { return status; }
        public void setStatus(String status) { this.status = status; }

        public String getStartDate() { return startDate; }
        public void setStartDate(String startDate) { this.startDate = startDate; }

        public String getEndDate() { return endDate; }
        public void setEndDate(String endDate) { this.endDate = endDate; }

        public int getWeeks() { return weeks; }
        public void setWeeks(int weeks) { this.weeks = weeks; }

        public int getTestDateCount() { return testDateCount; }
        public void setTestDateCount(int testDateCount) { this.testDateCount = testDateCount; }
    }
}
