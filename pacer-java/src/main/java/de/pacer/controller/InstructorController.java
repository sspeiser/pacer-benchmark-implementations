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
import org.springframework.validation.BindingResult;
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
import java.util.stream.Collectors;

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

    /** Collect all instructor candidates: staff users + course instructors */
    private List<User> collectInstructorCandidates(Course course) {
        Set<User> candidates = new LinkedHashSet<>();
        // Staff users
        candidates.addAll(userRepository.findStaffUsers());
        // Course instructors
        candidates.addAll(courseUserRepository.findInstructorUsersByCourseId(course.getId()));
        return new ArrayList<>(candidates);
    }

    /** Sort course runs: semester descending (null last), study program asc, course level asc */
    private List<CourseRun> sortedRuns(List<CourseRun> runs) {
        return runs.stream()
                .sorted(Comparator.<CourseRun, String>comparing(r -> r.getSemester(), Comparator.nullsLast(Comparator.reverseOrder()))
                        .thenComparing(r -> r.getStudyProgram() != null ? r.getStudyProgram() : "", Comparator.naturalOrder())
                        .thenComparing(r -> r.getCourseLevel() != null ? r.getCourseLevel() : "", Comparator.naturalOrder()))
                .toList();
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
    // Course runs — List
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

        // Fetch all runs of the course with instructor eagerly loaded
        List<CourseRun> allRuns = courseRunRepository.findByCourseWithInstructor(course);

        // Apply filters
        List<CourseRun> filtered = new ArrayList<>(allRuns);

        // Status filter
        if (status != null && !status.isBlank() && !"all".equals(status)) {
            final String filterStatus = status.toLowerCase();
            filtered = filtered.stream()
                    .filter(r -> filterStatus.equals(Optional.ofNullable(r.getStatus()).map(String::toLowerCase).orElse("")))
                    .toList();
        }

        // Scope filter
        if ("my".equals(scope)) {
            filtered = filtered.stream()
                    .filter(r -> r.getInstructorUser() != null && r.getInstructorUser().getId().equals(user.getId()))
                    .toList();
        }

        List<CourseRun> sorted = sortedRuns(filtered);

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : sorted) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", sorted);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("currentUser", user);
        model.addAttribute("selectedStatus", status != null ? status : "all");
        model.addAttribute("selectedScope", scope != null ? scope : "all");
        return "courses/course_run_list";
    }

    // =========================================================================
    // Course runs — Create
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        populateFormModel(model, course, run);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) String instructorUserId,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format (unless Demo)
        if (!"demo".equalsIgnoreCase(status)) {
            if (semester != null && !semester.isBlank()) {
                if (!SEMESTER_PATTERN.matcher(semester).matches()) {
                    model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                    CourseRun run = new CourseRun();
                    run.setCourse(course);
                    // Pre-fill with submitted values
                    run.setTitle(title);
                    run.setSemester(semester);
                    run.setStudyProgram(studyProgram);
                    run.setCourseLevel(courseLevel);
                    if (instructorUserId != null && !instructorUserId.isBlank()) {
                        try {
                            run.setInstructorUser(userRepository.findById(Long.parseLong(instructorUserId)).orElse(null));
                        } catch (NumberFormatException ignored) {}
                    }
                    run.setStatus(status);
                    try {
                        run.setStartDate(LocalDate.parse(startDate));
                        run.setEndDate(LocalDate.parse(endDate));
                    } catch (Exception ignored) {}
                    run.setWeeks(weeks);
                    populateFormModel(model, course, run);
                    model.addAttribute("ctx", ctx);
                    model.addAttribute("course", course);
                    model.addAttribute("run", run);
                    model.addAttribute("currentUser", user);
                    return "courses/course_run_form";
                }
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        if (instructorUserId != null && !instructorUserId.isBlank()) {
            try {
                run.setInstructorUser(userRepository.findById(Long.parseLong(instructorUserId)).orElse(null));
            } catch (NumberFormatException ignored) {}
        }
        run.setStatus(status.toLowerCase());
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course runs — Edit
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

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        populateFormModel(model, course, run);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false) String semester,
                                @RequestParam(required = false) String studyProgram,
                                @RequestParam(required = false) String courseLevel,
                                @RequestParam(name = "instructor", required = false) String instructorUserId,
                                @RequestParam(defaultValue = "active") String status,
                                @RequestParam String startDate,
                                @RequestParam String endDate,
                                @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format (unless Demo)
        if (!"demo".equalsIgnoreCase(status)) {
            if (semester != null && !semester.isBlank()) {
                if (!SEMESTER_PATTERN.matcher(semester).matches()) {
                    CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                            .filter(r -> r.getCourse().getId().equals(course.getId()))
                            .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                    model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                    populateFormModel(model, course, run);
                    model.addAttribute("ctx", ctx);
                    model.addAttribute("course", course);
                    // Build a temporary run with the submitted values for display
                    CourseRun displayRun = new CourseRun();
                    displayRun.setId(run.getId());
                    displayRun.setCourse(course);
                    displayRun.setTitle(title);
                    displayRun.setSemester(semester);
                    displayRun.setStudyProgram(studyProgram);
                    displayRun.setCourseLevel(courseLevel);
                    if (instructorUserId != null && !instructorUserId.isBlank()) {
                        try {
                            displayRun.setInstructorUser(userRepository.findById(Long.parseLong(instructorUserId)).orElse(null));
                        } catch (NumberFormatException ignored) {}
                    }
                    displayRun.setStatus(status);
                    try {
                        displayRun.setStartDate(LocalDate.parse(startDate));
                        displayRun.setEndDate(LocalDate.parse(endDate));
                    } catch (Exception ignored) {}
                    displayRun.setWeeks(weeks);
                    model.addAttribute("run", displayRun);
                    model.addAttribute("currentUser", user);
                    return "courses/course_run_form";
                }
            }
        }

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);

        // Handle instructor: empty string means clear assignment
        if (instructorUserId == null || instructorUserId.isBlank()) {
            run.setInstructorUser(null);
        } else {
            try {
                run.setInstructorUser(userRepository.findById(Long.parseLong(instructorUserId)).orElse(null));
            } catch (NumberFormatException ignored) {
                run.setInstructorUser(null);
            }
        }

        run.setStatus(status.toLowerCase());
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    /** Populate common form model attributes (study programs, course levels, instructor candidates) */
    private void populateFormModel(Model model, Course course, CourseRun run) {
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("instructorCandidates", collectInstructorCandidates(course));
        model.addAttribute("statuses", List.of("active", "completed", "demo"));
    }

    // =========================================================================
    // Course runs — Test dates page (relocated under run address)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates")
    public String testDatesPage(@PathVariable String slug,
                                @PathVariable Long id,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        Map<Long, Integer> registrationCounts = new HashMap<>();
        for (TestDate td : testDates) {
            registrationCounts.put(td.getId(), testRegistrationRepository.findByTestDateWithDetails(td).size());
        }

        // Pre-load results per test date for inline record results
        Map<Long, List<TestRegistration>> registrationsByTestId = new HashMap<>();
        for (TestDate td : testDates) {
            List<TestRegistration> regs = testRegistrationRepository.findByTestDateWithDetails(td);
            registrationsByTestId.put(td.getId(), regs);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("registrationsByTestId", registrationsByTestId);
        model.addAttribute("currentUser", user);
        return "courses/course_run_testdates";
    }

    // =========================================================================
    // Course runs — Test date generation form (separate page)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates/create")
    public String createTestDatesForm(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("currentUser", user);
        return "courses/create_test_dates";
    }

    @PostMapping("/courseruns/{id}/testdates/create")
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

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    // =========================================================================
    // Course runs — Schedule page (legacy, redirects to testdates)
    // =========================================================================

    @GetMapping("/courseruns/{id}/schedule")
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        // Keep the old route working by redirecting to testdates page
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    // =========================================================================
    // Record test results (relocated under run address)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{testDateId}/results")
    public String recordTestResultsForm(@PathVariable String slug,
                                        @PathVariable Long runId,
                                        @PathVariable Long testDateId,
                                        @AuthenticationPrincipal UserDetails principal,
                                        Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
        for (TestRegistration reg : registrations) {
            testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
        }

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(runId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/courseruns/{runId}/testdates/{testDateId}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long runId,
                                    @PathVariable Long testDateId,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        // Validate all percentage inputs first
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            String percentageStr = params.get(prefix + "percentage");
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double value = Double.parseDouble(percentageStr.trim());
                    if (value < 0 || value > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100. '" + percentageStr.trim() + "' is out of range.");
                        return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() + "/testdates/" + testDateId + "/results";
                    }
                } catch (NumberFormatException e) {
                    redirectAttributes.addFlashAttribute("errorMessage",
                            "'" + percentageStr.trim() + "' is not a valid number.");
                    return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() + "/testdates/" + testDateId + "/results";
                }
            }
        }

        // All validation passed — save results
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
                    result.setPercentage(Double.parseDouble(percentageStr.trim()));
                } catch (NumberFormatException ignored) {}
            } else {
                result.setPercentage(null);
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() + "/testdates/" + testDateId + "/results";
    }

    // =========================================================================
    // Export test date registrations (relocated under run address)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{testDateId}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long runId,
                               @PathVariable Long testDateId,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + testDateId + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Registered At,Attended,Percentage,Passed");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            writer.printf("%s,%s,%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    result != null ? (result.isAttended() ? "Yes" : "No") : "",
                    result != null && result.getPercentage() != null ? result.getPercentage() : "",
                    result != null && result.getPassed() != null ? (result.getPassed() ? "Passed" : "Failed") : "");
        }
    }

    // =========================================================================
    // Legacy routes — redirect to new paths
    // =========================================================================

    @GetMapping("/courseruns/{id}/create-test-dates")
    public String legacyCreateTestDates(@PathVariable String slug,
                                        @PathVariable Long id) {
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates/create";
    }

    @GetMapping("/test-dates/{id}/results")
    public String legacyTestResults(@PathVariable String slug,
                                    @PathVariable Long id) {
        // Find the test date to redirect properly to record results page
        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() + "/testdates/" + id + "/results";
    }

    @GetMapping("/test-dates/{id}/export")
    public void legacyExportTestDate(@PathVariable String slug,
                                     @PathVariable Long id,
                                     @AuthenticationPrincipal UserDetails principal,
                                     HttpServletResponse response) throws Exception {
        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(resolveCourse(slug).getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        // Delegate to the new export handler logic inline
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        response.setContentType("text/csv");
        String filename = "testdate_" + id + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Registered At,Attended,Percentage,Passed");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            writer.printf("%s,%s,%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    result != null ? (result.isAttended() ? "Yes" : "No") : "",
                    result != null && result.getPercentage() != null ? result.getPercentage() : "",
                    result != null && result.getPassed() != null ? (result.getPassed() ? "Passed" : "Failed") : "");
        }
    }

    @PostMapping("/courseruns/{id}/create-test-dates")
    public String legacyCreateTestDatesPost(@PathVariable String slug,
                                            @PathVariable Long id) {
        // Redirect to the new form (POST with old names won't work)
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates/create";
    }

    @PostMapping("/test-dates/{id}/results")
    public String legacyRecordTestResults(@PathVariable String slug,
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

            String percentageStr = params.get(prefix + "percentage");
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double value = Double.parseDouble(percentageStr.trim());
                    if (value < 0 || value > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100. '" + percentageStr.trim() + "' is out of range.");
                        return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() + "/testdates/" + id + "/results";
                    }
                } catch (NumberFormatException e) {
                    redirectAttributes.addFlashAttribute("errorMessage",
                            "'" + percentageStr.trim() + "' is not a valid number.");
                    return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() + "/testdates/" + id + "/results";
                }
            }
        }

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
                    result.setPercentage(Double.parseDouble(percentageStr.trim()));
                } catch (NumberFormatException ignored) {}
            } else {
                result.setPercentage(null);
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() + "/testdates/" + id + "/results";
    }
}
