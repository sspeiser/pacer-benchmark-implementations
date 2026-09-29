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
import java.time.format.DateTimeParseException;
import java.util.*;
import java.util.regex.Pattern;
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

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final Set<String> RUN_STATUSES = Set.of("active", "completed", "demo");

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

        List<CourseRun> runs = courseRunRepository.findWithInstructorByCourse(course);

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        if ("mine".equalsIgnoreCase(scope)) {
            runs = runs.stream()
                    .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId()))
                    .toList();
        }
        if (RUN_STATUSES.contains(statusFilter.toLowerCase())) {
            runs = runs.stream()
                    .filter(r -> statusFilter.equalsIgnoreCase(r.getStatus()))
                    .toList();
        }

        // Semester descending (unset last), then study program ascending,
        // then course level ascending (unset last within their group).
        runs = runs.stream().sorted(
                Comparator.<CourseRun, Boolean>comparing(r -> r.getSemester() == null || r.getSemester().isBlank(),
                        Comparator.reverseOrder())
                .thenComparing(r -> r.getSemester() == null ? "" : r.getSemester(),
                        Comparator.reverseOrder())
                .thenComparing(r -> r.getStudyProgram() == null || r.getStudyProgram().isBlank(),
                        Comparator.naturalOrder())
                .thenComparing(r -> r.getStudyProgram() == null ? "" : r.getStudyProgram(),
                        Comparator.naturalOrder())
                .thenComparing(r -> r.getCourseLevel() == null || r.getCourseLevel().isBlank(),
                        Comparator.naturalOrder())
                .thenComparing(r -> r.getCourseLevel() == null ? "" : r.getCourseLevel(),
                        Comparator.naturalOrder()))
                .toList();

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // ----------------------------------------------------------------------
    // Create / edit
    // ----------------------------------------------------------------------

    private List<User> instructorCandidates(Course course, CourseRun run) {
        // Every staff user of the application together with every instructor
        // of the course; the run's currently assigned instructor (if any) is
        // always among the options.
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.putIfAbsent(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.putIfAbsent(cu.getUser().getId(), cu.getUser());
        }
        if (run != null && run.getInstructor() != null) {
            Long id = run.getInstructor().getId();
            if (!byId.containsKey(id)) {
                userRepository.findById(id).ifPresent(u -> byId.put(u.getId(), u));
            }
        }
        return byId.values().stream()
                .sorted(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER))
                .toList();
    }

    private String statusValidationError(String status, String semester) {
        if (status == null || !RUN_STATUSES.contains(status.toLowerCase())) {
            return "Status must be one of Active, Completed or Demo.";
        }
        // Semester format rule: an entered semester must match for every
        // status except Demo (a Demo run may have any value, or none at all).
        String sem = semester == null ? "" : semester.trim();
        if (!sem.isEmpty() && !"demo".equalsIgnoreCase(status)
                && !SEMESTER_PATTERN.matcher(sem).matches()) {
            return "Semester must look like 2026-WS or 2026-SS.";
        }
        return null;
    }

    private CourseRun applyRunFields(Course course, CourseRun run,
                                     String title, String semester, String studyProgram,
                                     String courseLevel, String instructorId, String status,
                                     String startDate, String endDate, Integer weeks,
                                     String excludedWeeks, Integer testDateCount) {
        run.setCourse(course);
        run.setTitle(title == null ? "" : title);
        run.setSemester(semester == null || semester.isBlank() ? null : semester.trim());
        run.setStudyProgram(studyProgram == null || studyProgram.isBlank() ? null : studyProgram.trim());
        run.setCourseLevel(courseLevel == null || courseLevel.isBlank() ? null : courseLevel.trim());
        if (instructorId == null || instructorId.isBlank()) {
            run.setInstructor(null);
        } else {
            run.setInstructor(userRepository.findById(Long.valueOf(instructorId))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Instructor not found")));
        }
        run.setStatus(status.toLowerCase());
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks != null && weeks > 0 ? weeks : 12);
        // Excluded weeks: comma/space-separated week numbers (or existing JSON like "[2,5]") -> JSON array.
        List<Integer> excluded = new ArrayList<>();
        if (excludedWeeks != null) {
            for (String tok : excludedWeeks.split("[\\[\\],\\s]+")) {
                String t = tok.trim();
                if (t.isEmpty()) continue;
                try { excluded.add(Integer.parseInt(t)); } catch (NumberFormatException ignored) {}
            }
        }
        run.setExcludedWeeks(excluded.stream().map(String::valueOf).collect(Collectors.joining(",", "[", "]")));
        run.setTestDateCount(testDateCount != null && testDateCount > 0 ? testDateCount : 6);
        return run;
    }

    @GetMapping({"/courseruns/new", "/courseruns/new/"})
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", null);
        model.addAttribute("isCreate", true);
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
        model.addAttribute("formTitle", "");
        model.addAttribute("formSemester", "");
        model.addAttribute("formStudyProgram", "");
        model.addAttribute("formCourseLevel", "");
        model.addAttribute("formInstructorId", null);
        model.addAttribute("formStatus", "active");
        model.addAttribute("formStartDate", null);
        model.addAttribute("formEndDate", null);
        model.addAttribute("formWeeks", 12);
        model.addAttribute("formExcludedWeeks", "");
        model.addAttribute("formTestDateCount", 6);
        model.addAttribute("candidates", instructorCandidates(course, null));
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping({"/courseruns/new", "/courseruns/new/"})
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam(name = "title") String title,
                                  @RequestParam(name = "semester", required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) String instructorId,
                                  @RequestParam(name = "status", defaultValue = "active") String status,
                                  @RequestParam(name = "start_date") String startDate,
                                  @RequestParam(name = "end_date") String endDate,
                                  @RequestParam(name = "weeks", required = false) Integer weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", required = false) Integer testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        String error;
        try {
            error = statusValidationError(status, semester);
            if (error == null) {
                applyRunFields(course, run, title, semester, studyProgram, courseLevel, instructorId,
                        status, startDate, endDate, weeks, excludedWeeks, testDateCount);
            }
        } catch (DateTimeParseException e) {
            error = "Start date and end date must be valid dates.";
        }
        if (error != null) {
            redirectAttributes.addFlashAttribute("errorMessage", error);
            return "redirect:/courses/" + slug + "/instructor/courseruns/new/";
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("isCreate", false);
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + run.getId() + "/edit/");
        model.addAttribute("formTitle", run.getTitle());
        model.addAttribute("formSemester", run.getSemester() == null ? "" : run.getSemester());
        model.addAttribute("formStudyProgram", run.getStudyProgram() == null ? "" : run.getStudyProgram());
        model.addAttribute("formCourseLevel", run.getCourseLevel() == null ? "" : run.getCourseLevel());
        model.addAttribute("formInstructorId", run.getInstructor() == null ? null : run.getInstructor().getId());
        model.addAttribute("formStatus", run.getStatus() == null ? "active" : run.getStatus());
        model.addAttribute("formStartDate", run.getStartDate() == null ? null : run.getStartDate().toString());
        model.addAttribute("formEndDate", run.getEndDate() == null ? null : run.getEndDate().toString());
        model.addAttribute("formWeeks", run.getWeeks());
        String excludedWeeksDisplay = run.getExcludedWeeks() == null ? "" :
                run.getExcludedWeeks().replaceAll("^[\\s\\[]+|[\\s\\],]+$", "");
        model.addAttribute("formExcludedWeeks", excludedWeeksDisplay);
        model.addAttribute("formTestDateCount", run.getTestDateCount());
        model.addAttribute("candidates", instructorCandidates(course, run));
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping({"/courseruns/{id}/edit", "/courseruns/{id}/edit/"})
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam(name = "title") String title,
                                @RequestParam(name = "semester", required = false) String semester,
                                @RequestParam(name = "study_program", required = false) String studyProgram,
                                @RequestParam(name = "course_level", required = false) String courseLevel,
                                @RequestParam(name = "instructor", required = false) String instructorId,
                                @RequestParam(name = "status", defaultValue = "active") String status,
                                @RequestParam(name = "start_date") String startDate,
                                @RequestParam(name = "end_date") String endDate,
                                @RequestParam(name = "weeks", required = false) Integer weeks,
                                @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                @RequestParam(name = "test_date_count", required = false) Integer testDateCount,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String error;
        try {
            error = statusValidationError(status, semester);
            if (error == null) {
                applyRunFields(course, run, title, semester, studyProgram, courseLevel, instructorId,
                        status, startDate, endDate, weeks, excludedWeeks, testDateCount);
            }
        } catch (DateTimeParseException e) {
            error = "Start date and end date must be valid dates.";
        }
        if (error != null) {
            redirectAttributes.addFlashAttribute("errorMessage", error);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit/";
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // ----------------------------------------------------------------------
    // Run test dates page
    // ----------------------------------------------------------------------

    @GetMapping({"/courseruns/{id}/testdates", "/courseruns/{id}/testdates/"})
    public String courseRunTestDates(@PathVariable String slug,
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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("currentUser", user);
        return "courses/course_run_testdates";
    }

    @GetMapping({"/courseruns/{id}/schedule", "/courseruns/{id}/schedule/"})
    public String courseRunSchedule(@PathVariable String slug,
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

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);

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

    @GetMapping({"/courseruns/{id}/create-test-dates", "/courseruns/{id}/create-test-dates/"})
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

    @PostMapping({"/courseruns/{id}/create-test-dates", "/courseruns/{id}/create-test-dates/"})
    @Transactional
    public String createTestDates(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam(name = "first_date") String firstDate,
                                  @RequestParam(name = "first_time") String firstTime,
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
        List<String> errors = new ArrayList<>();
        int saved = 0;

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            String scoreStr = params.get(prefix + "points");
            if (scoreStr != null && !scoreStr.isBlank()) {
                final Double score;
                try {
                    score = Double.parseDouble(scoreStr.trim());
                } catch (NumberFormatException e) {
                    errors.add("Score for " + reg.getUser().getDisplayName() + ": '" + scoreStr + "' is not a valid number.");
                    continue;
                }
                if (score < 0 || score > 100) {
                    errors.add("Score for " + reg.getUser().getDisplayName() + ": must be a percentage between 0 and 100 (got " + scoreStr + ").");
                    continue;
                }
            }

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            if (scoreStr != null && !scoreStr.isBlank()) {
                result.setPercentage(Double.parseDouble(scoreStr.trim()));
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
            saved++;
        }

        if (!errors.isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage", String.join(" ", errors));
        }
        if (saved > 0) {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
