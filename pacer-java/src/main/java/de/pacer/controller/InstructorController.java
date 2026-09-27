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
import java.util.stream.Stream;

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
    private final TestRepository testRepository;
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
                                TestRepository testRepository,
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
        this.testRepository = testRepository;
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

    private static final java.util.regex.Pattern SEMESTER_PATTERN =
            java.util.regex.Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final List<String> STUDY_PROGRAM_OPTIONS = List.of("BIF", "BWI");
    private static final List<String> COURSE_LEVEL_OPTIONS = List.of("PRO-1", "PRO-2");

    private static final List<String> RUN_STATUSES = List.of("active", "completed", "demo");

    private String listUrl(String slug) {
        return "/courses/" + slug + "/instructor/courseruns";
    }

    /** Instructor candidates: every staff user plus every instructor of the course, sorted by username. */
    private List<User> instructorCandidates(Course course, User currentInstructor) {
        Map<Long, User> byId = new LinkedHashMap<>();
        userRepository.findAll().stream().filter(User::isStaff).forEach(u -> byId.putIfAbsent(u.getId(), u));
        courseUserRepository.findInstructorsByCourse(course).forEach(cu -> byId.putIfAbsent(cu.getUser().getId(), cu.getUser()));
        if (currentInstructor != null) {
            byId.putIfAbsent(currentInstructor.getId(), currentInstructor);
        }
        List<User> sorted = new ArrayList<>(byId.values());
        sorted.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        return sorted;
    }

    /** Puts the create/edit form's working values and option sets on the model. */
    private void addRunFormModel(Model model, Course course, User currentInstructor,
                                 String title, String semester, String studyProgram, String courseLevel,
                                 String instructorUsername, String status, String startDate, String endDate,
                                 int weeks, String excludedWeeks, int testDateCount) {
        model.addAttribute("studyProgramOptions", STUDY_PROGRAM_OPTIONS);
        model.addAttribute("courseLevelOptions", COURSE_LEVEL_OPTIONS);
        model.addAttribute("instructorCandidates", instructorCandidates(course, currentInstructor));
        model.addAttribute("title", title == null ? "" : title);
        model.addAttribute("semester", semester == null ? "" : semester);
        model.addAttribute("studyProgram", studyProgram == null ? "" : studyProgram);
        model.addAttribute("courseLevel", courseLevel == null ? "" : courseLevel);
        model.addAttribute("instructor", instructorUsername == null ? "" : instructorUsername);
        model.addAttribute("status", status == null || status.isBlank() ? "active" : status);
        model.addAttribute("startDate", startDate == null ? "" : startDate);
        model.addAttribute("endDate", endDate == null ? "" : endDate);
        model.addAttribute("weeks", weeks);
        model.addAttribute("excludedWeeks", excludedWeeks == null ? "" : excludedWeeks);
        model.addAttribute("testDateCount", testDateCount);
    }

    private String validateRunInput(String title, String semester, String status,
                                    LocalDate startDate, LocalDate endDate) {
        if (title == null || title.isBlank()) return "Title is required.";
        if (!RUN_STATUSES.contains(status)) return "Status must be active, completed or demo.";
        if (startDate == null) return "Enter a valid start date.";
        if (endDate == null) return "Enter a valid end date.";
        // The semester format rule applies to whatever value is entered, for every
        // status except Demo; an empty semester stays unset (surfaced as
        // "Needs review" in the list) and is not rejected.
        if (!"demo".equals(status)
                && semester != null && !semester.isBlank()
                && !SEMESTER_PATTERN.matcher(semester).matches()) {
            return "Semester must look like 2026-WS or 2026-SS.";
        }
        return null;
    }

    private void applyRunValues(CourseRun run, Course course, String title, String semester,
                                String studyProgram, String courseLevel, User instructor,
                                String status, LocalDate startDate, LocalDate endDate,
                                int weeks, String excludedWeeks, int testDateCount) {
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(blankToNull(semester));
        run.setStudyProgram(blankToNull(studyProgram));
        run.setCourseLevel(blankToNull(courseLevel));
        run.setInstructor(instructor);
        run.setStatus(status);
        run.setStartDate(startDate);
        run.setEndDate(endDate);
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeksToJson(excludedWeeks));
        run.setTestDateCount(testDateCount);
    }

    private static String blankToNull(String s) {
        return s == null || s.isBlank() ? null : s.trim();
    }

    /** Free text of week numbers ("2, 5") -> the JSON shape stored on the run ("[2, 5]"). */
    private static String excludedWeeksToJson(String input) {
        List<Integer> values = new ArrayList<>();
        if (input != null) {
            for (String part : input.split("[;,\\s]+")) {
                if (part.isEmpty()) continue;
                try {
                    values.add(Integer.parseInt(part));
                } catch (NumberFormatException ignored) { }
            }
        }
        if (values.isEmpty()) return "[]";
        String inner = values.stream().map(String::valueOf)
                .collect(java.util.stream.Collectors.joining(", "));
        return "[" + inner + "]";
    }

    private static String excludedWeeksToInput(String json) {
        if (json == null) return "";
        String inner = json.trim();
        if (inner.startsWith("[")) inner = inner.substring(1);
        if (inner.endsWith("]")) inner = inner.substring(0, inner.length() - 1);
        return inner.trim();
    }

    private CourseRun loadRunForCourse(Long id, Course course) {
        return courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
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

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseOrderByStartDate(course));
        if (RUN_STATUSES.contains(statusFilter)) {
            runs = runs.stream().filter(r -> statusFilter.equals(r.getStatus())).toList();
        }
        if ("my".equals(scope)) {
            runs = runs.stream()
                    .filter(r -> r.getInstructor() != null
                            && r.getInstructor().getId().equals(user.getId()))
                    .toList();
        }
        runs = new ArrayList<>(runs);

        // Semester descending (unset last), then study program ascending, then course level ascending.
        Comparator<CourseRun> ordering = Comparator
                .comparing((CourseRun r) -> r.getSemester() == null || r.getSemester().isBlank())
                .thenComparing(r -> r.getSemester() == null || r.getSemester().isBlank() ? "" : r.getSemester(),
                        Comparator.reverseOrder())
                .thenComparing(r -> r.getStudyProgram() == null ? "\u001fff" : r.getStudyProgram())
                .thenComparing(r -> r.getCourseLevel() == null ? "\u001fff" : r.getCourseLevel())
                .thenComparing(CourseRun::getId);
        runs.sort(ordering);

        Map<Long, Long> testDateCounts = new HashMap<>();
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        for (CourseRun run : runs) {
            testDateCounts.put(run.getId(), (long) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            // Enrolled excludes staff-role users; a Demo run's enrollments count as zero.
            long enrolled = 0;
            if (!"demo".equals(run.getStatus())) {
                enrolled = courseRunEnrollmentRepository.findByCourseRunWithUser(run).stream()
                        .filter(e -> !e.getUser().isStaff())
                        .count();
            }
            enrollmentCounts.put(run.getId(), enrolled);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scopeFilter", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run create / edit
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String newCourseRun(@PathVariable String slug,
                               @AuthenticationPrincipal UserDetails principal,
                               Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("mode", "create");
        model.addAttribute("formAction", listUrl(slug) + "/new");
        addRunFormModel(model, course, null, "", "", "", "", "", "active",
                "", "", 12, "", 6);
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam(name = "title", required = false) String title,
                                  @RequestParam(name = "semester", required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) String instructorUsername,
                                  @RequestParam(name = "status", defaultValue = "active") String status,
                                  @RequestParam(name = "start_date", required = false) String startDateRaw,
                                  @RequestParam(name = "end_date", required = false) String endDateRaw,
                                  @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        LocalDate startDate = null;
        LocalDate endDate = null;
        try { startDate = LocalDate.parse(startDateRaw.trim()); } catch (Exception ignored) { }
        try { endDate = LocalDate.parse(endDateRaw.trim()); } catch (Exception ignored) { }

        String error = validateRunInput(title, semester, status, startDate, endDate);
        User instructor = null;
        if (error == null && instructorUsername != null && !instructorUsername.isBlank()) {
            instructor = userRepository.findByUsername(instructorUsername).orElse(null);
            if (instructor == null) {
                error = "Unknown instructor.";
            }
        }

        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("mode", "create");
            model.addAttribute("formAction", listUrl(slug) + "/new");
            model.addAttribute("errorMessage", error);
            addRunFormModel(model, course, instructor,
                    title, semester, studyProgram, courseLevel, instructorUsername, status,
                    startDateRaw, endDateRaw, weeks, excludedWeeks, testDateCount);
            model.addAttribute("currentUser", user);
            return "courses/courserun_form";
        }

        CourseRun run = new CourseRun();
        applyRunValues(run, course, title, semester, studyProgram, courseLevel, instructor,
                status, startDate, endDate, weeks, excludedWeeks, testDateCount);
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:" + listUrl(slug);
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

        CourseRun run = loadRunForCourse(id, course);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("mode", "edit");
        model.addAttribute("formAction", listUrl(slug) + "/" + id + "/edit");
        addRunFormModel(model, course, run.getInstructor(),
                run.getTitle(), run.getSemester(), run.getStudyProgram(), run.getCourseLevel(),
                run.getInstructor() == null ? "" : run.getInstructor().getUsername(),
                run.getStatus(),
                run.getStartDate() == null ? "" : run.getStartDate().toString(),
                run.getEndDate() == null ? "" : run.getEndDate().toString(),
                run.getWeeks(), excludedWeeksToInput(run.getExcludedWeeks()), run.getTestDateCount());
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String saveCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam(name = "title", required = false) String title,
                                @RequestParam(name = "semester", required = false) String semester,
                                @RequestParam(name = "study_program", required = false) String studyProgram,
                                @RequestParam(name = "course_level", required = false) String courseLevel,
                                @RequestParam(name = "instructor", required = false) String instructorUsername,
                                @RequestParam(name = "status", defaultValue = "active") String status,
                                @RequestParam(name = "start_date", required = false) String startDateRaw,
                                @RequestParam(name = "end_date", required = false) String endDateRaw,
                                @RequestParam(name = "weeks", defaultValue = "12") int weeks,
                                @RequestParam(name = "excluded_weeks", required = false) String excludedWeeks,
                                @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = loadRunForCourse(id, course);

        LocalDate startDate = null;
        LocalDate endDate = null;
        try { startDate = LocalDate.parse(startDateRaw.trim()); } catch (Exception ignored) { }
        try { endDate = LocalDate.parse(endDateRaw.trim()); } catch (Exception ignored) { }

        String error = validateRunInput(title, semester, status, startDate, endDate);
        User instructor = null;
        if (error == null && instructorUsername != null && !instructorUsername.isBlank()) {
            instructor = userRepository.findByUsername(instructorUsername).orElse(null);
            if (instructor == null) {
                error = "Unknown instructor.";
            }
        }

        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", run);
            model.addAttribute("mode", "edit");
            model.addAttribute("formAction", listUrl(slug) + "/" + id + "/edit");
            model.addAttribute("errorMessage", error);
            addRunFormModel(model, course, instructor != null ? instructor : run.getInstructor(),
                    title, semester, studyProgram, courseLevel, instructorUsername, status,
                    startDateRaw, endDateRaw, weeks, excludedWeeks, testDateCount);
            model.addAttribute("currentUser", user);
            return "courses/courserun_form";
        }

        applyRunValues(run, course, title, semester, studyProgram, courseLevel, instructor,
                status, startDate, endDate, weeks, excludedWeeks, testDateCount);
        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:" + listUrl(slug);
    }

    // =========================================================================
    // Run test-dates page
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

        CourseRun run = loadRunForCourse(id, course);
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
    // Run overview
    // =========================================================================

    /** The roster of a run: the course users of everyone enrolled in it, excluding
     *  staff-role users; a Demo run's enrollments contribute to no overview. */
    private List<CourseUser> runRoster(CourseRun run, Course course) {
        if ("demo".equals(run.getStatus())) return List.of();
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        List<CourseUser> roster = new ArrayList<>();
        for (CourseRunEnrollment e : enrollments) {
            if (e.getUser().isStaff()) continue;
            courseUserRepository.findWithUserByUserAndCourse(e.getUser(), course)
                    .ifPresent(roster::add);
        }
        roster.sort(Comparator.comparing(cu -> cu.getUser().getUsername(), String.CASE_INSENSITIVE_ORDER));
        return roster;
    }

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

        CourseRun run = loadRunForCourse(id, course);
        List<CourseUser> roster = runRoster(run, course);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, roster);

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"run_overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Tests Registered,Tests Passed,Failed,To Review,Next Unit,Next Test,Status");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%s,%s,%s%n",
                        csv(row.user().getDisplayName()), csv(row.user().getEmail()), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed(),
                        row.inconsistentResults(),
                        csv(row.nextUnit()), csv(row.nextTest()),
                        row.status().label());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("activePage", "run-overview-" + run.getId());
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    /** Quote a CSV cell only when it contains a comma, quote, or newline. */
    private static String csv(String s) {
        if (s == null) return "";
        if (s.indexOf(',') < 0 && s.indexOf('"') < 0 && s.indexOf('\n') < 0 && s.indexOf('\r') < 0) return s;
        return "\"" + s.replace("\"", "\"\"") + "\"";
    }

    // =========================================================================
    // Run enrollments
    // =========================================================================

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

        CourseRun run = loadRunForCourse(id, course);

        List<CourseRunEnrollment> enrollmentList = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        enrollmentList = new ArrayList<>(enrollmentList);

        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);

        List<EnrolledRow> enrolled = new ArrayList<>();
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollmentList) {
            CourseUser cu = courseUserRepository.findByUserAndCourse(e.getUser(), course).orElse(null);
            if (cu == null) continue;
            enrolledUserIds.add(cu.getUser().getId());
            // Move candidates: the course's runs this participant is not already
            // enrolled in (the run being moved from is among their enrollments,
            // so it is never offered).
            Set<Long> heldRunIds = courseRunEnrollmentRepository.findByUserAndCourseId(cu.getUser(), course.getId())
                    .stream().map(CourseRunEnrollment::getCourseRun)
                    .map(CourseRun::getId).collect(java.util.stream.Collectors.toSet());
            List<CourseRun> moveCandidates = allRuns.stream()
                    .filter(r -> !heldRunIds.contains(r.getId()))
                    .toList();
            enrolled.add(new EnrolledRow(e, cu, moveCandidates));
        }

        List<CourseUser> candidates = courseUserRepository.findParticipantsByCourse(course).stream()
                .filter(cu -> !enrolledUserIds.contains(cu.getUser().getId()))
                .sorted(Comparator.comparing(cu -> cu.getUser().getUsername(), String.CASE_INSENSITIVE_ORDER))
                .toList();

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrolled", enrolled);
        model.addAttribute("candidates", candidates);
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    /** One enrolled participant: the enrollment, the course user's id (for remove/move
     *  actions), and the candidate runs for "Move to another run". */
    public record EnrolledRow(CourseRunEnrollment enrollment, CourseUser courseUser,
                              List<CourseRun> moveCandidates) {}

    /** Refuses a mutating attempt by someone who cannot instruct, redirecting back
     *  to the enrollments page with the explanation. */
    private String refuseNonInstructor(CourseContext ctx, String slug, Long runId, RedirectAttributes redirectAttributes) {
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/enrollments";
        }
        return null;
    }

    @PostMapping("/courseruns/{id}/enrollments")
    @Transactional
    public String enrollInRun(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam(name = "course_user_id") Long courseUserId,
                              @AuthenticationPrincipal UserDetails principal,
                              RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
        String refused = refuseNonInstructor(ctx, slug, id, redirectAttributes);
        if (refused != null) return refused;

        CourseRun run = loadRunForCourse(id, course);
        CourseUser target = courseUserRepository.findById(courseUserId)
                .filter(cu -> cu.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(target.getUser(), run).isPresent()) {
            redirectAttributes.addFlashAttribute("infoMessage", "Already enrolled in this run.");
        } else {
            long count = courseRunEnrollmentRepository.countByCourseRun(run);
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(target.getUser());
            enrollment.setCourseRun(run);
            enrollment.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(enrollment);
            redirectAttributes.addFlashAttribute("successMessage",
                    "Enrolled " + target.getUser().getUsername() + " in " + run.getTitle() + ".");
        }
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/{courseUserId}/remove")
    @Transactional
    public String removeFromRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @PathVariable Long courseUserId,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
        String refused = refuseNonInstructor(ctx, slug, id, redirectAttributes);
        if (refused != null) return refused;

        CourseRun run = loadRunForCourse(id, course);
        CourseUser target = courseUserRepository.findById(courseUserId)
                .filter(cu -> cu.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        courseRunEnrollmentRepository.findByUserAndCourseRun(target.getUser(), run)
                .ifPresent(courseRunEnrollmentRepository::delete);
        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + target.getUser().getUsername() + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/{courseUserId}/move")
    @Transactional
    public String moveToRun(@PathVariable String slug,
                            @PathVariable Long id,
                            @PathVariable Long courseUserId,
                            @RequestParam(name = "target_run_id") Long targetRunId,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
        String refused = refuseNonInstructor(ctx, slug, id, redirectAttributes);
        if (refused != null) return refused;

        CourseRun run = loadRunForCourse(id, course);
        CourseRun target = courseRunRepository.findWithCourseById(targetRunId)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        CourseUser targetParticipant = courseUserRepository.findById(courseUserId)
                .filter(cu -> cu.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(targetParticipant.getUser(), target).isPresent()) {
            redirectAttributes.addFlashAttribute("infoMessage", "Already enrolled in that run.");
        } else {
            // Move: leave the source enrollment, join the target. Recorded test
            // results are tied to the user, not the enrollment, so nothing is lost.
            courseRunEnrollmentRepository.findByUserAndCourseRun(targetParticipant.getUser(), run)
                    .ifPresent(courseRunEnrollmentRepository::delete);
            long count = courseRunEnrollmentRepository.countByCourseRun(target);
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(targetParticipant.getUser());
            enrollment.setCourseRun(target);
            enrollment.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(enrollment);
            redirectAttributes.addFlashAttribute("successMessage",
                    "Moved " + targetParticipant.getUser().getUsername() + " to " + target.getTitle() + ".");
        }
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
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

        // The add walk-in form's participant list (course participants, by username)
        // and each relevant user's next not-yet-passed test (the default target
        // test for add/change actions).
        List<User> addParticipants = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            addParticipants.add(cu.getUser());
        }
        addParticipants.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));

        List<Test> courseTests = testRepository.findByCourseOrderByRunningNumber(course);

        Map<Long, Test> nextTestByUser = new HashMap<>();
        for (User candidate : List.copyOf(Stream.concat(
                addParticipants.stream(),
                registrations.stream().map(TestRegistration::getUser)).toList())) {
            if (nextTestByUser.containsKey(candidate.getId())) continue;
            nextTestByUser.put(candidate.getId(), nextNotYetPassedTest(candidate, course).orElse(null));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("addParticipants", addParticipants);
        model.addAttribute("courseTests", courseTests);
        model.addAttribute("nextTestByUser", nextTestByUser);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    /**
     * The participant's next not-yet-passed test: the lowest-numbered course test
     * for which they have no recorded passing result (attended and graded as
     * passed). A failed, missed, registered-for, or ungraded test does not count
     * as passed, so it can still be the next not-yet-passed test.
     */
    private Optional<Test> nextNotYetPassedTest(User user, Course course) {
        List<TestRegistration> userRegs = testRegistrationRepository.findByUserAndCourseId(user, course.getId());
        for (Test test : testRepository.findByCourseOrderByRunningNumber(course)) {
            boolean passed = false;
            for (TestRegistration reg : userRegs) {
                if (!reg.getTest().getId().equals(test.getId())) continue;
                if ("demo".equals(reg.getTestDate().getCourseRun().getStatus())) continue;
                TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
                if (result != null && result.isAttended() && Boolean.TRUE.equals(result.getPassed())) {
                    passed = true;
                    break;
                }
            }
            if (!passed) return Optional.of(test);
        }
        return Optional.empty();
    }

    // =========================================================================
    // Record test results — corrections (walk-ins, changing a registration's test)
    // =========================================================================

    /** Add a participant of the course to this test date (walk-in). No result is
     *  created; the new registration has no score and no pass/fail. */
    @PostMapping("/test-dates/{id}/results/add")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam(name = "user_id") Long participantId,
                            @RequestParam(name = "test_id", required = false) Long testId,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        String backTo = "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";

        Optional<User> participantOpt = Optional.ofNullable(participantId).flatMap(userRepository::findById);
        Optional<CourseUser> courseUser = participantOpt.flatMap(p -> courseUserRepository.findByUserAndCourse(p, course));
        if (courseUser.isEmpty() || !courseUser.get().isParticipant()) {
            redirectAttributes.addFlashAttribute("errorMessage", "Choose a participant of this course.");
            return backTo;
        }
        User participant = courseUser.get().getUser();

        Test test;
        if (testId != null) {
            test = testRepository.findById(testId)
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElse(null);
            if (test == null) {
                redirectAttributes.addFlashAttribute("errorMessage", "Choose a test of this course.");
                return backTo;
            }
        } else {
            test = nextNotYetPassedTest(participant, course).orElse(null);
            if (test == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        participant.getDisplayName() + " has no next not-yet-passed test — choose a test explicitly.");
                return backTo;
            }
        }

        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, test, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getDisplayName() + " is already registered for " + test.getTitle() + " on this test date.");
            return backTo;
        }

        TestRegistration reg = new TestRegistration();
        reg.setUser(participant);
        reg.setTest(test);
        reg.setTestDate(testDate);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                participant.getDisplayName() + " registered for " + test.getTitle() + ".");
        return backTo;
    }

    /** Change which test an existing registration on this date is for. The
     *  registration stays on the same test date; any recorded result, attendance
     *  and note on it are untouched (they belong to the registration, not the test). */
    @PostMapping("/test-dates/{id}/results/{regId}/change-test")
    @Transactional
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @PathVariable Long regId,
                                         @RequestParam(name = "test_id", required = false) Long testId,
                                         @AuthenticationPrincipal UserDetails principal,
                                         RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        String backTo = "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";

        TestRegistration reg = testRegistrationRepository.findWithTestDateById(regId)
                .filter(r -> r.getTestDate().getId().equals(id))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        Test test;
        if (testId != null) {
            test = testRepository.findById(testId)
                    .filter(t -> t.getCourse().getId().equals(course.getId()))
                    .orElse(null);
            if (test == null) {
                redirectAttributes.addFlashAttribute("errorMessage", "Choose a test of this course.");
                return backTo;
            }
        } else {
            test = nextNotYetPassedTest(reg.getUser(), course).orElse(null);
            if (test == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        reg.getUser().getDisplayName() + " has no next not-yet-passed test — choose a test explicitly.");
                return backTo;
            }
        }

        if (testRegistrationRepository.findByUserAndTestAndTestDate(reg.getUser(), test, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    reg.getUser().getDisplayName() + " is already registered for " + test.getTitle() + " on this test date.");
            return backTo;
        }

        reg.setTest(test);
        testRegistrationRepository.save(reg);

        redirectAttributes.addFlashAttribute("successMessage",
                "Registration for " + reg.getUser().getDisplayName() + " moved to " + test.getTitle() + ".");
        return backTo;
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
        StringBuilder rejectedScores = new StringBuilder();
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
                Double score;
                try {
                    score = Double.parseDouble(scoreStr.trim());
                } catch (NumberFormatException e) {
                    score = null;
                }
                if (score == null || score < 0 || score > 100) {
                    // Rejected: leave the stored score unchanged and explain why.
                    if (rejectedScores.length() > 0) {
                        rejectedScores.append("; ");
                    }
                    rejectedScores.append("Score for ")
                            .append(reg.getUser().getDisplayName())
                            .append(" (Test #").append(reg.getTest().getRunningNumber())
                            .append(": ").append(reg.getTest().getTitle()).append(")")
                            .append(" was not saved: score must be a number between 0 and 100 (%)");
                } else {
                    result.setScore(score);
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

        if (rejectedScores.length() > 0) {
            redirectAttributes.addFlashAttribute("errorMessage", rejectedScores.toString());
        }
        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
