package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.domain.Unit;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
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
import java.util.stream.Collectors;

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

    private de.pacer.web.CourseContext buildContext(User user, Course course) {
        CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        return de.pacer.web.CourseContext.from(course, cu, user.isStaff());
    }

    private void requireInstructor(de.pacer.web.CourseContext ctx) {
        if (!ctx.canInstruct()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Instructor access required");
        }
    }

    /**
     * Gather candidates for the instructor dropdown: every staff user + every course instructor.
     */
    private List<User> gatherInstructorCandidates(Course course) {
        Set<Long> seenIds = new HashSet<>();
        List<User> candidates = new ArrayList<>();

        // Staff users first
        for (User u : userRepository.findByIsStaffTrue()) {
            if (seenIds.add(u.getId())) {
                candidates.add(u);
            }
        }

        // Then course instructors
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            if (seenIds.add(cu.getUser().getId())) {
                candidates.add(cu.getUser());
            }
        }

        return candidates;
    }

    private static final String SEMESTER_PATTERN = "^\\d{4}-(SS|WS)$";

    /** Validate semester format. Returns null if valid, or error message string. */
    private String validateSemester(String semester, String status) {
        // Demo runs are exempt from the format rule
        if ("demo".equalsIgnoreCase(status)) {
            return null;
        }
        if (semester == null || semester.isBlank()) {
            return null; // empty is fine — it shows as "Needs review"
        }
        if (!semester.matches(SEMESTER_PATTERN)) {
            return "Semester must look like 2026-WS or 2026-SS.";
        }
        return null;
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
    // Course runs — LIST (handles both /courseruns and /courseruns/)
    // =========================================================================

    @GetMapping({"/courseruns", "/courseruns/"})
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false) String status,
                                 @RequestParam(required = false) String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs;
        String effectiveStatus = (status != null && !status.isBlank()) ? status : null;
        String effectiveScope = (scope != null && !scope.isBlank()) ? scope : "all";

        if ("my".equals(effectiveScope)) {
            // Only runs assigned to the current user
            List<CourseRun> myRuns = courseRunRepository.findByCourseAndInstructorSorted(course, user.getId());
            if (effectiveStatus != null) {
                myRuns = myRuns.stream()
                        .filter(r -> effectiveStatus.equals(r.getStatus()))
                        .collect(Collectors.toList());
            }
            runs = myRuns;
        } else if (effectiveStatus != null) {
            runs = courseRunRepository.findByCourseAndStatusSorted(course, effectiveStatus);
        } else {
            runs = courseRunRepository.findByCourseSorted(course);
        }

        // Build enrollment count map
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
        }

        // Build test date count map
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            testDateCounts.put(run.getId(), (long) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("currentUser", user);
        model.addAttribute("selectedStatus", effectiveStatus != null ? effectiveStatus : "");
        model.addAttribute("selectedScope", effectiveScope);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs — CREATE
    // =========================================================================

    @GetMapping({"/courseruns/new", "/courseruns/new/"})
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", new CourseRun());
        model.addAttribute("instructorCandidates", gatherInstructorCandidates(course));
        model.addAttribute("currentUser", user);
        return "courses/create_course_run";
    }

    @PostMapping({"/courseruns/new", "/courseruns/new/"})
    @Transactional
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String study_program,
                                  @RequestParam(required = false) String course_level,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String start_date,
                                  @RequestParam String end_date,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false) String excluded_weeks,
                                  @RequestParam(defaultValue = "6") int test_date_count,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format (Demo is exempt)
        String semError = validateSemester(semester != null ? semester.trim() : null, status);
        if (semError != null) {
            redirectAttributes.addFlashAttribute("errorMessage", semError);
            redirectAttributes.addFlashAttribute("form_title", title);
            redirectAttributes.addFlashAttribute("form_semester", semester != null ? semester.trim() : "");
            redirectAttributes.addFlashAttribute("form_study_program", study_program);
            redirectAttributes.addFlashAttribute("form_course_level", course_level);
            redirectAttributes.addFlashAttribute("form_instructor", instructor);
            redirectAttributes.addFlashAttribute("form_status", status);
            redirectAttributes.addFlashAttribute("form_start_date", start_date);
            redirectAttributes.addFlashAttribute("form_end_date", end_date);
            redirectAttributes.addFlashAttribute("form_weeks", weeks);
            redirectAttributes.addFlashAttribute("form_excluded_weeks", excluded_weeks);
            redirectAttributes.addFlashAttribute("form_test_date_count", test_date_count);
            return "redirect:/courses/" + slug + "/instructor/courseruns/new/";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester.trim() : null);
        run.setStudyProgram(study_program != null && !study_program.isBlank() ? study_program : null);
        run.setCourseLevel(course_level != null && !course_level.isBlank() ? course_level : null);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(start_date));
        run.setEndDate(LocalDate.parse(end_date));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excluded_weeks != null ? excluded_weeks : "[]");
        run.setTestDateCount(test_date_count);

        // Resolve instructor
        if (instructor != null && !instructor.isBlank()) {
            userRepository.findByEmail(instructor).ifPresent(run::setInstructor);
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    // =========================================================================
    // Course runs — EDIT
    // =========================================================================

    @GetMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String editCourseRunForm(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Ensure current instructor is in the candidates list
        List<User> candidates = gatherInstructorCandidates(course);
        if (run.getInstructor() != null) {
            boolean found = candidates.stream().anyMatch(u -> u.getId().equals(run.getInstructor().getId()));
            if (!found) {
                candidates.add(run.getInstructor());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("currentUser", user);
        return "courses/edit_course_run";
    }

    @PostMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    @Transactional
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false) String semester,
                                @RequestParam(required = false) String study_program,
                                @RequestParam(required = false) String course_level,
                                @RequestParam(required = false) String instructor,
                                @RequestParam(defaultValue = "active") String status,
                                @RequestParam String start_date,
                                @RequestParam String end_date,
                                @RequestParam(defaultValue = "12") int weeks,
                                @RequestParam(required = false) String excluded_weeks,
                                @RequestParam(defaultValue = "6") int test_date_count,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate semester format (Demo is exempt)
        String semError = validateSemester(semester != null ? semester.trim() : null, status);
        if (semError != null) {
            redirectAttributes.addFlashAttribute("errorMessage", semError);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit/";
        }

        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester.trim() : null);
        run.setStudyProgram(study_program != null && !study_program.isBlank() ? study_program : null);
        run.setCourseLevel(course_level != null && !course_level.isBlank() ? course_level : null);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(start_date));
        run.setEndDate(LocalDate.parse(end_date));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excluded_weeks != null ? excluded_weeks : "[]");
        run.setTestDateCount(test_date_count);

        // Resolve instructor — empty string means clear assignment
        if (instructor != null && !instructor.isBlank()) {
            userRepository.findByEmail(instructor).ifPresent(run::setInstructor);
        } else {
            run.setInstructor(null);
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    // =========================================================================
    // Course run — TEST DATES page (relocated under run address)
    // =========================================================================

    @GetMapping({"/courseruns/{id}/testdates", "/courseruns/{id}/testdates/"})
    public String courseRunTestDates(@PathVariable String slug,
                                     @PathVariable Long id,
                                     @AuthenticationPrincipal UserDetails principal,
                                     Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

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
        return "courses/courserun_testdates";
    }

    // =========================================================================
    // Course run — SCHEDULE (kept at existing location)
    // =========================================================================

    @GetMapping("/courseruns/{id}/schedule")
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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

    @GetMapping("/courseruns/{id}/schedule/")
    public String courseRunScheduleWithSlash(@PathVariable String slug,
                                             @PathVariable Long id,
                                             @AuthenticationPrincipal UserDetails principal,
                                             Model model) {
        return courseRunSchedule(slug, id, principal, model);
    }

    // =========================================================================
    // Test date creation — form (relocated under run address)
    // =========================================================================

    @GetMapping("/courseruns/{id}/create-test-dates")
    public String createTestDatesForm(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
                // Registration deadline: midnight before the test
                td.setRegistrationDeadline(LocalDateTime.of(current.minusDays(1), LocalTime.of(23, 59, 59)));
                testDateRepository.save(td);
                generated++;
            }
            current = current.plusWeeks(intervalWeeks);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates/";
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + id + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Attended,Score (%),Passed,Registered At");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            String attendedStr = result != null && result.isAttended() ? "true" : "false";
            String scoreStr = result != null && result.getScore() != null
                    ? String.valueOf(result.getScore()) : "";
            String passedStr = result != null && result.getPassed() != null
                    ? (result.getPassed() ? "true" : "false") : "";
            writer.printf("%s,%s,%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    attendedStr,
                    scoreStr,
                    passedStr,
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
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
        de.pacer.web.CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        // Validate all scores before saving any
        StringBuilder validationError = new StringBuilder();
        Map<String, Double> validatedScores = new HashMap<>();
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String scoreStr = params.get(prefix + "score");
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    double score = Double.parseDouble(scoreStr.trim());
                    if (score < 0 || score > 100) {
                        validationError.append("Score ")
                                .append(scoreStr.trim())
                                .append(" for ").append(reg.getUser().getDisplayName())
                                .append(" is outside the valid range (0-100). ");
                    } else {
                        validatedScores.put(prefix, score);
                    }
                } catch (NumberFormatException e) {
                    validationError.append("Invalid score ")
                            .append(scoreStr.trim())
                            .append(" for ").append(reg.getUser().getDisplayName())
                            .append(". ");
                }
            } else {
                validatedScores.put(prefix, null);
            }
        }

        if (validationError.length() > 0) {
            redirectAttributes.addFlashAttribute("errorMessage", validationError.toString());
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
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

            Double score = validatedScores.get(prefix);
            result.setScore(score);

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
}
