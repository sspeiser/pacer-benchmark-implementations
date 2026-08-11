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
    private final TestRepository testRepository;
    private final UserRepository userRepository;
    private final UnitProgressRepository unitProgressRepository;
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
                                TestRepository testRepository,
                                UserRepository userRepository,
                                UnitProgressRepository unitProgressRepository,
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
        this.testRepository = testRepository;
        this.userRepository = userRepository;
        this.unitProgressRepository = unitProgressRepository;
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

    private static final String ENROLLMENT_DENIED = "Only instructors can change enrollments.";

    /** Refusal for enrollment mutations: redirect back with the message instead of a bare 403. */
    private String refuseEnrollmentChange(String slug, Long runId, RedirectAttributes redirectAttributes) {
        redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_DENIED);
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments/";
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
        List<CourseRun> runs = courseRunRepository.findByCourseWithInstructor(course);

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

        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course).stream()
                .filter(cu -> !cu.getUser().isStaff())
                .toList();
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

    private static final java.util.regex.Pattern SEMESTER_FORMAT =
            java.util.regex.Pattern.compile("\\d{4}-(SS|WS)");
    private static final String SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS.";

    private static boolean isBlank(String s) {
        return s == null || s.isBlank();
    }

    private static String blankToNull(String s) {
        return isBlank(s) ? null : s.trim();
    }

    /**
     * Demo runs are exempt from the semester format rule; every other status
     * enforces it on any semester that is provided. A blank semester stays
     * unset (the list surfaces the run as needing review).
     */
    private boolean semesterInvalid(String semester, String status) {
        if ("demo".equals(status) || isBlank(semester)) return false;
        return !SEMESTER_FORMAT.matcher(semester.trim()).matches();
    }

    /** Staff users plus the course's instructors; the currently assigned instructor is always included. */
    private List<User> instructorCandidates(Course course, CourseRun run) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        if (run != null && run.getInstructor() != null) {
            byId.put(run.getInstructor().getId(), run.getInstructor());
        }
        List<User> candidates = new ArrayList<>(byId.values());
        candidates.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        return candidates;
    }

    /** Parses "2, 5" (or "2 5") into the stored JSON form "[2, 5]"; blank means none. */
    private static String parseExcludedWeeks(String raw) {
        if (isBlank(raw)) return "[]";
        List<String> weeks = new ArrayList<>();
        for (String token : raw.split("[,;\\s\\[\\]]+")) {
            if (token.isBlank()) continue;
            try {
                weeks.add(String.valueOf(Integer.parseInt(token.trim())));
            } catch (NumberFormatException ignored) {}
        }
        return "[" + String.join(", ", weeks) + "]";
    }

    private static LocalDate parseDateOrNull(String raw) {
        if (isBlank(raw)) return null;
        try {
            return LocalDate.parse(raw.trim());
        } catch (Exception e) {
            return null;
        }
    }

    private void applyCourseRunForm(CourseRun run, Course course, Map<String, String> params) {
        run.setCourse(course);
        run.setTitle(params.getOrDefault("title", "").trim());
        run.setSemester(blankToNull(params.get("semester")));
        run.setStudyProgram(blankToNull(params.get("study_program")));
        run.setCourseLevel(blankToNull(params.get("course_level")));
        String instructorId = blankToNull(params.get("instructor"));
        run.setInstructor(instructorId == null ? null
                : userRepository.findById(Long.valueOf(instructorId)).orElse(null));
        String status = blankToNull(params.get("status"));
        run.setStatus(status == null ? "active" : status.toLowerCase());

        int weeks = 12;
        try {
            String w = blankToNull(params.get("weeks"));
            if (w != null) weeks = Integer.parseInt(w);
        } catch (NumberFormatException ignored) {}
        run.setWeeks(weeks);

        LocalDate start = parseDateOrNull(params.get("start_date"));
        if (start == null) start = run.getStartDate() != null ? run.getStartDate() : LocalDate.now();
        LocalDate end = parseDateOrNull(params.get("end_date"));
        if (end == null) end = run.getEndDate() != null ? run.getEndDate() : start.plusWeeks(weeks);
        run.setStartDate(start);
        run.setEndDate(end);

        run.setExcludedWeeks(parseExcludedWeeks(params.get("excluded_weeks")));
        int testDateCount = 6;
        try {
            String c = blankToNull(params.get("test_date_count"));
            if (c != null) testDateCount = Integer.parseInt(c);
        } catch (NumberFormatException ignored) {}
        run.setTestDateCount(testDateCount);
    }

    private void populateRunFormModel(Model model, CourseRun run) {
        model.addAttribute("titleVal", run != null ? run.getTitle() : "");
        model.addAttribute("semesterVal", run != null && run.getSemester() != null ? run.getSemester() : "");
        model.addAttribute("studyProgramVal", run != null && run.getStudyProgram() != null ? run.getStudyProgram() : "");
        model.addAttribute("courseLevelVal", run != null && run.getCourseLevel() != null ? run.getCourseLevel() : "");
        model.addAttribute("instructorIdVal", run != null && run.getInstructor() != null ? run.getInstructor().getId() : null);
        model.addAttribute("statusVal", run != null && run.getStatus() != null ? run.getStatus() : "active");
        model.addAttribute("startDateVal", run != null && run.getStartDate() != null ? run.getStartDate().toString() : "");
        model.addAttribute("endDateVal", run != null && run.getEndDate() != null ? run.getEndDate().toString() : "");
        model.addAttribute("weeksVal", run != null ? run.getWeeks() : 12);
        model.addAttribute("excludedWeeksVal", run != null && run.getExcludedWeeks() != null
                ? run.getExcludedWeeks().replaceAll("[\\[\\]]", "") : "");
        model.addAttribute("testDateCountVal", run != null ? run.getTestDateCount() : 6);
    }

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

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));
        if (!"all".equals(statusFilter)) {
            runs.removeIf(r -> !statusFilter.equals(r.getStatus()));
        }
        if ("mine".equals(scope)) {
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
        }
        // Semester descending (unset last), then study program and course level ascending.
        runs.sort(Comparator
                .comparing((CourseRun r) -> isBlank(r.getSemester()) ? 1 : 0)
                .thenComparing(r -> isBlank(r.getSemester()) ? "" : r.getSemester(), Comparator.reverseOrder())
                .thenComparing(r -> isBlank(r.getStudyProgram()) ? "\uFFFF" : r.getStudyProgram())
                .thenComparing(r -> isBlank(r.getCourseLevel()) ? "\uFFFF" : r.getCourseLevel()));

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            // Progression figures exclude staff users and demo-run enrollments.
            long enrolled = "demo".equals(run.getStatus())
                    ? 0L : courseRunEnrollmentRepository.countNonStaffByCourseRun(run);
            enrollmentCounts.put(run.getId(), enrolled);
            testDateCounts.put(run.getId(), testDateRepository.countByCourseRun(run));
        }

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

    @GetMapping("/courseruns/new")
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("heading", "Create course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
        model.addAttribute("candidates", instructorCandidates(course, null));
        populateRunFormModel(model, null);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam Map<String, String> params,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        String status = blankToNull(params.get("status"));
        status = status == null ? "active" : status.toLowerCase();
        if (semesterInvalid(params.get("semester"), status)) {
            redirectAttributes.addFlashAttribute("errorMessage", SEMESTER_ERROR);
            return "redirect:/courses/" + slug + "/instructor/courseruns/new/";
        }

        CourseRun run = new CourseRun();
        applyCourseRunForm(run, course, params);
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("heading", "Edit course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
        model.addAttribute("candidates", instructorCandidates(course, run));
        populateRunFormModel(model, run);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam Map<String, String> params,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String status = blankToNull(params.get("status"));
        status = status == null ? "active" : status.toLowerCase();
        if (semesterInvalid(params.get("semester"), status)) {
            redirectAttributes.addFlashAttribute("errorMessage", SEMESTER_ERROR);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit/";
        }

        applyCourseRunForm(run, course, params);
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    @GetMapping("/courseruns/{id}/testdates")
    public String courseRunTestDates(@PathVariable String slug,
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
    // Course-run overview and enrollments
    // =========================================================================

    @GetMapping("/courseruns/{id}/overview")
    public String courseRunOverview(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam(required = false) String format,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model,
                                    HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        List<User> enrolled = enrollments.stream()
                .map(CourseRunEnrollment::getUser)
                .filter(u -> !u.isStaff())
                .toList();
        Map<Long, String> paceByUserId = new HashMap<>();
        Map<Long, Long> runCounts = new HashMap<>();
        for (User u : enrolled) {
            courseUserRepository.findByUserAndCourse(u, course)
                    .ifPresent(cu -> paceByUserId.put(u.getId(), cu.getPace()));
            long count = courseRunEnrollmentRepository.findByUserAndCourseId(u, course.getId()).stream()
                    .filter(e -> !"demo".equals(e.getCourseRun().getStatus()))
                    .count();
            runCounts.put(u.getId(), count);
        }
        List<ProgressService.RunParticipantRow> rows = progressService.getRunOverview(course, enrolled, paceByUserId);
        List<ProgressService.NextTestSummaryRow> nextTestSummary = progressService.buildNextTestSummary(course, rows);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"run_" + id + "_overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Completed,Total Units,Tests Passed,Total Tests,Test Failures,Open Failures,Days Since Last Attended,Registered Ahead,Status");
            for (ProgressService.RunParticipantRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%s,%s,%s,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsCompleted(), row.totalUnits(),
                        row.testsPassed(), row.totalTests(), row.testsFailed(),
                        row.openFailures() != null ? row.openFailures() : "",
                        row.daysSinceLastAttended() != null ? row.daysSinceLastAttended() : "",
                        row.registeredAhead() ? "yes" : "",
                        row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("nextTestSummary", nextTestSummary);
        model.addAttribute("runCounts", runCounts);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    // =========================================================================
    // Student detail (read-only)
    // =========================================================================

    /** One test registration with its recorded result (null while awaiting one). */
    public record StudentSittingRow(TestRegistration registration, TestResult result, String scoreDisplay) {}

    @GetMapping("/students/{userId}")
    public String studentDetail(@PathVariable String slug,
                                @PathVariable Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        User student = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Student not found"));

        String pace = courseUserRepository.findByUserAndCourse(student, course)
                .map(CourseUser::getPace)
                .orElse("normal");
        ProgressService.RunParticipantRow row = progressService
                .getRunOverview(course, List.of(student), Map.of(student.getId(), pace))
                .get(0);

        // Same figure the run overview shows: enrollments excluding demo runs.
        List<CourseRunEnrollment> enrollments = new ArrayList<>(
                courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId()));
        enrollments.sort(Comparator.comparingInt(CourseRunEnrollment::getSequence));
        long runCount = enrollments.stream()
                .filter(e -> !"demo".equals(e.getCourseRun().getStatus()))
                .count();

        Test nextTest = row.nextTestId() == null ? null
                : testRepository.findById(row.nextTestId()).orElse(null);

        List<UnitProgress> unitProgress = unitProgressRepository
                .findByUserAndCourseIdFetchUnit(student, course.getId()).stream()
                .filter(up -> up.getStartedAt() != null)
                .sorted(Comparator.comparingInt(up -> up.getUnit().getRunningNumber()))
                .toList();

        List<StudentSittingRow> sittings = new ArrayList<>();
        for (TestRegistration reg : testRegistrationRepository
                .findByUserAndCourseIdWithTestAndDate(student, course.getId())) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            String scoreDisplay = null;
            if (result != null && result.getScore() != null) {
                double score = result.getScore();
                scoreDisplay = score == Math.floor(score)
                        ? String.valueOf((long) score) : String.valueOf(score);
            }
            sittings.add(new StudentSittingRow(reg, result, scoreDisplay));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("student", student);
        model.addAttribute("pace", row.pace());
        model.addAttribute("row", row);
        model.addAttribute("runCount", runCount);
        model.addAttribute("nextTest", nextTest);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("unitProgress", unitProgress);
        model.addAttribute("sittings", sittings);
        model.addAttribute("currentUser", user);
        return "courses/student_detail";
    }

    @GetMapping("/courseruns/{id}/enrollments")
    public String courseRunEnrollments(@PathVariable String slug,
                                       @PathVariable Long id,
                                       @AuthenticationPrincipal UserDetails principal,
                                       Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) {
            enrolledUserIds.add(e.getUser().getId());
        }
        List<CourseUser> candidates = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) {
                candidates.add(cu);
            }
        }
        candidates.sort(Comparator.comparing(cu -> cu.getUser().getUsername(), String.CASE_INSENSITIVE_ORDER));

        // Per enrollment: the course's other runs the participant is not already in.
        List<CourseRun> allRuns = courseRunRepository.findByCourseWithInstructor(course);
        Map<Long, List<CourseRun>> moveTargets = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            Set<Long> heldRunIds = new HashSet<>();
            for (CourseRunEnrollment held : courseRunEnrollmentRepository.findByUserAndCourseId(e.getUser(), course.getId())) {
                heldRunIds.add(held.getCourseRun().getId());
            }
            List<CourseRun> targets = new ArrayList<>();
            for (CourseRun r : allRuns) {
                if (!heldRunIds.contains(r.getId())) {
                    targets.add(r);
                }
            }
            moveTargets.put(e.getId(), targets);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("candidates", candidates);
        model.addAttribute("moveTargets", moveTargets);
        model.addAttribute("canManage", ctx.canInstruct());
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/enroll")
    public String enrollInCourseRun(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam(name = "course_user_id") Long courseUserId,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(slug, id, redirectAttributes);
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseUser cu = courseUserRepository.findWithUserById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = cu.getUser();
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(participant, run).isEmpty()) {
            int sequence = courseRunEnrollmentRepository.findByUserAndCourseId(participant, course.getId()).size() + 1;
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(participant);
            enrollment.setCourseRun(run);
            enrollment.setSequence(sequence);
            courseRunEnrollmentRepository.save(enrollment);
        }
        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + participant.getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/remove")
    public String removeFromCourseRun(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @PathVariable Long enrollmentId,
                                      @AuthenticationPrincipal UserDetails principal,
                                      RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(slug, id, redirectAttributes);
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithUserAndCourseRunById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        courseRunEnrollmentRepository.delete(enrollment);
        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + enrollment.getUser().getUsername() + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/move")
    public String moveToAnotherRun(@PathVariable String slug,
                                   @PathVariable Long id,
                                   @PathVariable Long enrollmentId,
                                   @RequestParam(name = "target_run_id") Long targetRunId,
                                   @AuthenticationPrincipal UserDetails principal,
                                   RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            return refuseEnrollmentChange(slug, id, redirectAttributes);
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findWithUserAndCourseRunById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun target = courseRunRepository.findWithCourseById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = enrollment.getUser();
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(participant, target).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already enrolled in " + target.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        // Re-pointing the enrollment leaves registrations and results untouched.
        enrollment.setCourseRun(target);
        courseRunEnrollmentRepository.save(enrollment);
        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + " to " + target.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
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
        writer.println("Name,Email,Test,Registered At,Percentage");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            String percentage = (result != null && result.getScore() != null)
                    ? result.getScore().toString() : "";
            writer.printf("%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    percentage);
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

        List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        List<CourseUser> participants = new ArrayList<>(courseUserRepository.findParticipantsByCourse(course));
        participants.sort(Comparator.comparing(cu -> cu.getUser().getUsername(), String.CASE_INSENSITIVE_ORDER));

        // Per registration: the participant's next not-yet-passed test, pre-selected
        // in the row's change-test select.
        Map<Long, Long> defaultTestIds = new HashMap<>();
        for (TestRegistration reg : registrations) {
            Test next = nextNotYetPassedTest(reg.getUser(), course, tests);
            if (next != null) defaultTestIds.put(reg.getId(), next.getId());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("tests", tests);
        model.addAttribute("participants", participants);
        model.addAttribute("defaultTestIds", defaultTestIds);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    /**
     * The lowest-numbered test of the course for which the participant has no
     * passing result (across all their runs); null if they passed every test.
     */
    private Test nextNotYetPassedTest(User participant, Course course, List<Test> testsInOrder) {
        Map<Long, ProgressService.TestOutcome> outcomes =
                progressService.aggregateTestOutcomes(participant, course.getId());
        for (Test test : testsInOrder) {
            ProgressService.TestOutcome outcome = outcomes.get(test.getId());
            if (!ProgressService.isPassedResult(outcome == null ? null : outcome.result())) {
                return test;
            }
        }
        return null;
    }

    /**
     * The test an instructor correction targets: the explicitly chosen one, or the
     * participant's next not-yet-passed test when none was chosen. Returns null
     * (with an error flash set) if no test was chosen and every test is passed.
     */
    private Test resolveChosenTest(String testIdRaw, User participant, Course course,
                                   RedirectAttributes redirectAttributes) {
        if (!isBlank(testIdRaw)) {
            return testRepository.findById(Long.valueOf(testIdRaw.trim()))
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        }
        Test next = nextNotYetPassedTest(participant, course,
                testRepository.findByCourseOrderByRunningNumber(course));
        if (next == null) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " has passed every test — please choose a test explicitly.");
        }
        return next;
    }

    @PostMapping("/test-dates/{id}/add-participant")
    public String addWalkInRegistration(@PathVariable String slug,
                                        @PathVariable Long id,
                                        @RequestParam(name = "user_id") Long userId,
                                        @RequestParam(name = "test_id", required = false) String testIdRaw,
                                        @AuthenticationPrincipal UserDetails principal,
                                        RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String redirect = "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        Test test = resolveChosenTest(testIdRaw, participant, course, redirectAttributes);
        if (test == null) return redirect;

        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, test, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + test.getTitle()
                    + " on this test date.");
            return redirect;
        }

        // A walk-in is an ordinary registration: no result, no score, no pass/fail.
        TestRegistration reg = new TestRegistration();
        reg.setUser(participant);
        reg.setTest(test);
        reg.setTestDate(testDate);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Registered " + participant.getUsername() + " for " + test.getTitle() + ".");
        return redirect;
    }

    @PostMapping("/test-dates/{id}/registrations/{regId}/change-test")
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @PathVariable Long regId,
                                         @RequestParam(name = "test_id", required = false) String testIdRaw,
                                         @AuthenticationPrincipal UserDetails principal,
                                         RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        TestRegistration reg = testRegistrationRepository.findWithTestDateById(regId)
                .filter(r -> r.getTestDate().getId().equals(testDate.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User participant = reg.getUser();
        String redirect = "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        Test target = resolveChosenTest(testIdRaw, participant, course, redirectAttributes);
        if (target == null) return redirect;

        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, target, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for " + target.getTitle()
                    + " on this test date.");
            return redirect;
        }

        // Re-pointing the registration leaves its result (attendance, score,
        // pass/fail, notes) untouched.
        reg.setTest(target);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + "'s registration to " + target.getTitle() + ".");
        return redirect;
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

        // Validate all scores first: one invalid value means nothing is saved.
        Map<Long, Double> scores = new HashMap<>();
        for (TestRegistration reg : registrations) {
            String scoreStr = params.get("reg_" + reg.getId() + "_score");
            if (scoreStr == null || scoreStr.isBlank()) continue;
            Double score = null;
            try {
                score = Double.valueOf(scoreStr.trim());
            } catch (NumberFormatException ignored) {}
            if (score == null || score.isNaN() || score < 0 || score > 100) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Results not saved: score \"" + scoreStr.trim() + "\" for "
                        + reg.getUser().getDisplayName()
                        + " is invalid — scores are percentages and must be between 0 and 100.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
            scores.put(reg.getId(), score);
        }

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            String passedStr = params.get(prefix + "passed");
            String notes = params.get(prefix + "notes");
            boolean hasInput = attendedStr != null
                    || scores.containsKey(reg.getId())
                    || (passedStr != null && !passedStr.isBlank())
                    || (notes != null && !notes.isBlank());
            if (!hasInput) continue;

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            if (scores.containsKey(reg.getId())) {
                result.setScore(scores.get(reg.getId()));
            }

            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            result.setNotes(notes);

            testResultRepository.save(result);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
