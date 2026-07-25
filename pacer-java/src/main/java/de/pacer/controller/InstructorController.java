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
import java.util.regex.Pattern;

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
    private static final List<String> STUDY_PROGRAMS = List.of("BIF", "BWI");
    private static final List<String> COURSE_LEVELS = List.of("PRO-1", "PRO-2");
    private static final List<String> STATUSES = List.of("active", "completed", "demo");

    // A blank <select> option (value="") submits "", not an absent parameter; normalize so
    // "missing" is consistently represented as null (used by the list's Needs review cells
    // and by the semester-format check).
    private String blankToNull(String s) {
        return (s == null || s.isBlank()) ? null : s;
    }

    // Union of every staff user and every instructor of the course, deduplicated, plus the
    // currently-assigned instructor (if any) so it is always among the options (R6).
    private List<User> instructorCandidates(Course course, User currentlyAssigned) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        if (currentlyAssigned != null) {
            byId.putIfAbsent(currentlyAssigned.getId(), currentlyAssigned);
        }
        List<User> candidates = new ArrayList<>(byId.values());
        candidates.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        return candidates;
    }

    private String excludedWeeksToText(String json) {
        if (json == null || json.isBlank() || json.equals("[]")) return "";
        String inner = json.trim();
        if (inner.startsWith("[")) inner = inner.substring(1);
        if (inner.endsWith("]")) inner = inner.substring(0, inner.length() - 1);
        return inner.trim();
    }

    private String textToExcludedWeeksJson(String text) {
        if (text == null || text.isBlank()) return "[]";
        List<String> parts = new ArrayList<>();
        for (String p : text.split("[,\\s]+")) {
            String t = p.trim();
            if (!t.isEmpty()) {
                try {
                    parts.add(String.valueOf(Integer.parseInt(t)));
                } catch (NumberFormatException ignored) {}
            }
        }
        return "[" + String.join(",", parts) + "]";
    }

    private List<User> populateFormModel(Model model, Course course, CourseContext ctx, User currentUser, User instructorForCandidates) {
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("studyPrograms", STUDY_PROGRAMS);
        model.addAttribute("courseLevels", COURSE_LEVELS);
        model.addAttribute("statuses", STATUSES);
        model.addAttribute("statusLabels", Map.of("active", "Active", "completed", "Completed", "demo", "Demo"));
        List<User> candidates = instructorCandidates(course, instructorForCandidates);
        model.addAttribute("instructors", candidates);
        model.addAttribute("currentUser", currentUser);
        return candidates;
    }

    // Resolves a submitted instructor id (string, possibly blank) against the given candidate
    // list so a validation-failure redisplay keeps the user's selection.
    private User resolveSubmittedInstructor(String instructorParam, List<User> candidates) {
        if (instructorParam == null || instructorParam.isBlank()) return null;
        try {
            long id = Long.parseLong(instructorParam.trim());
            return candidates.stream().filter(u -> u.getId() == id).findFirst().orElse(null);
        } catch (NumberFormatException e) {
            return null;
        }
    }

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(defaultValue = "all") String status,
                                 @RequestParam(defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));

        if (!"all".equalsIgnoreCase(status)) {
            runs.removeIf(r -> !status.equalsIgnoreCase(r.getStatus()));
        }
        if ("mine".equalsIgnoreCase(scope)) {
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
        }

        runs.sort(Comparator
                .comparing(CourseRun::getSemester, Comparator.nullsLast(Comparator.<String>reverseOrder()))
                .thenComparing(CourseRun::getStudyProgram, Comparator.nullsLast(Comparator.<String>naturalOrder()))
                .thenComparing(CourseRun::getCourseLevel, Comparator.nullsLast(Comparator.<String>naturalOrder())));

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.countByCourseRun(run));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusFilter", status.toLowerCase());
        model.addAttribute("scopeFilter", scope.toLowerCase());
        model.addAttribute("statusLabels", Map.of("active", "Active", "completed", "Completed", "demo", "Demo"));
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

        CourseRun run = new CourseRun();
        run.setWeeks(12);
        run.setTestDateCount(6);
        run.setStatus("active");

        populateFormModel(model, course, ctx, user, null);
        model.addAttribute("run", run);
        model.addAttribute("excludedWeeksText", "");
        model.addAttribute("formTitle", "Create course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new");
        model.addAttribute("submitLabel", "Create course run");
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam(name = "start_date") String startDate,
                                  @RequestParam(name = "end_date") String endDate,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeksText,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        semester = blankToNull(semester);
        studyProgram = blankToNull(studyProgram);
        courseLevel = blankToNull(courseLevel);

        boolean isDemo = "demo".equalsIgnoreCase(status);
        // A blank semester is allowed to persist (part of the Needs review state, filled in
        // later); only a present-but-malformed value is rejected — and never for Demo runs (R14).
        if (!isDemo && semester != null && !SEMESTER_PATTERN.matcher(semester).matches()) {
            CourseRun form = new CourseRun();
            form.setTitle(title);
            form.setSemester(semester);
            form.setStudyProgram(studyProgram);
            form.setCourseLevel(courseLevel);
            form.setStatus(status);
            form.setWeeks(weeks);
            form.setTestDateCount(testDateCount);
            try { form.setStartDate(LocalDate.parse(startDate)); } catch (Exception ignored) {}
            try { form.setEndDate(LocalDate.parse(endDate)); } catch (Exception ignored) {}

            List<User> candidates = populateFormModel(model, course, ctx, user, null);
            form.setInstructor(resolveSubmittedInstructor(instructor, candidates));
            model.addAttribute("run", form);
            model.addAttribute("excludedWeeksText", excludedWeeksText == null ? "" : excludedWeeksText);
            model.addAttribute("formTitle", "Create course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new");
            model.addAttribute("submitLabel", "Create course run");
            model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
            return "courses/courserun_form";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(textToExcludedWeeksJson(excludedWeeksText));
        run.setTestDateCount(testDateCount);
        if (instructor != null && !instructor.isBlank()) {
            userRepository.findById(Long.parseLong(instructor)).ifPresent(run::setInstructor);
        }
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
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

        populateFormModel(model, course, ctx, user, run.getInstructor());
        model.addAttribute("run", run);
        model.addAttribute("excludedWeeksText", excludedWeeksToText(run.getExcludedWeeks()));
        model.addAttribute("formTitle", "Edit course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit");
        model.addAttribute("submitLabel", "Save changes");
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam(name = "start_date") String startDate,
                                  @RequestParam(name = "end_date") String endDate,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeksText,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        semester = blankToNull(semester);
        studyProgram = blankToNull(studyProgram);
        courseLevel = blankToNull(courseLevel);

        boolean isDemo = "demo".equalsIgnoreCase(status);
        // A blank semester is allowed to persist (part of the Needs review state, filled in
        // later); only a present-but-malformed value is rejected — and never for Demo runs (R14).
        if (!isDemo && semester != null && !SEMESTER_PATTERN.matcher(semester).matches()) {
            run.setTitle(title);
            run.setSemester(semester);
            run.setStudyProgram(studyProgram);
            run.setCourseLevel(courseLevel);
            run.setStatus(status);
            run.setWeeks(weeks);
            run.setTestDateCount(testDateCount);
            try { run.setStartDate(LocalDate.parse(startDate)); } catch (Exception ignored) {}
            try { run.setEndDate(LocalDate.parse(endDate)); } catch (Exception ignored) {}

            List<User> candidates = populateFormModel(model, course, ctx, user, run.getInstructor());
            run.setInstructor(resolveSubmittedInstructor(instructor, candidates));
            model.addAttribute("run", run);
            model.addAttribute("excludedWeeksText", excludedWeeksText == null ? "" : excludedWeeksText);
            model.addAttribute("formTitle", "Edit course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit");
            model.addAttribute("submitLabel", "Save changes");
            model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
            return "courses/courserun_form";
        }

        run.setTitle(title);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(textToExcludedWeeksJson(excludedWeeksText));
        run.setTestDateCount(testDateCount);
        if (instructor != null && !instructor.isBlank()) {
            userRepository.findById(Long.parseLong(instructor)).ifPresent(run::setInstructor);
        } else {
            run.setInstructor(null);
        }
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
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
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("units", units);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
    }

    // =========================================================================
    // Test dates (per run)
    // =========================================================================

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
        return "courses/course_run_testdates";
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
                    double value = Double.parseDouble(percentageStr.trim());
                    if (value < 0 || value > 100) {
                        errors.add(reg.getUser().getDisplayName() + ": score must be between 0 and 100.");
                    } else {
                        result.setPercentage(value);
                    }
                } catch (NumberFormatException e) {
                    errors.add(reg.getUser().getDisplayName() + ": score must be a number.");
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

        if (!errors.isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Some scores were not saved: " + String.join(" ", errors));
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
