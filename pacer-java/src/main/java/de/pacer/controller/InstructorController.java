package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import de.pacer.web.CourseContext;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.MessageSource;
import org.springframework.context.i18n.LocaleContextHolder;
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
    private final MessageSource messageSource;

    @Value("^\\d{4}-(SS|WS)$")
    private String semesterPattern;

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
                                ProgressService progressService,
                                MessageSource messageSource) {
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
        this.messageSource = messageSource;
    }

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");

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

    static final String[] STUDY_PROGRAMS = {"BIF", "BWI"};
    static final String[] COURSE_LEVELS = {"PRO-1", "PRO-2"};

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
    // Course runs – list
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false) String status,
                                 @RequestParam(defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Gather instructor IDs eligible to supervise runs
        Set<Long> eligibleInstructorIds = new HashSet<>();
        // All staff users
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) {
                eligibleInstructorIds.add(u.getId());
            }
        }
        // All course instructors
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            eligibleInstructorIds.add(cu.getUser().getId());
        }

        List<CourseRun> allRuns = courseRunRepository.findByCourse(course);

        // Apply scope filter: "my" shows only runs assigned to current user
        if ("my".equalsIgnoreCase(scope)) {
            allRuns = allRuns.stream()
                    .filter(r -> r.getInstructor() != null && r.getInstructor().getId().equals(user.getId()))
                    .toList();
        }

        // Apply status filter: "active", "completed", "demo" – or all if empty/null/invalid
        String activeStatus = (status == null || status.isBlank() || "all".equalsIgnoreCase(status)) ? null : status.toLowerCase();
        List<CourseRun> filteredRuns;
        if (activeStatus != null) {
            filteredRuns = allRuns.stream()
                    .filter(r -> activeStatus.equals((r.getStatus() != null ? r.getStatus().toLowerCase() : "active")))
                    .toList();
        } else {
            filteredRuns = allRuns;
        }

        // Sort semester DESC, studyProgram ASC, courseLevel ASC; unset semester sorts last
        filteredRuns.sort(new Comparator<CourseRun>() {
            @Override
            public int compare(CourseRun a, CourseRun b) {
                String sa = a.getSemester();
                String sb = b.getSemester();
                // null semester → "sorts last"
                if (sa == null && sb != null) return 1;
                if (sb == null && sa != null) return -1;
                if (sa == null && sb == null) {
                    // Both unset – compare by id for stable sort
                    return Long.compare(a.getId(), b.getId());
                }
                int cmp = sa.compareTo(sb);  // DESC on semester: negate for descending
                if (cmp != 0) return -cmp;
                String spa = a.getStudyProgram() != null ? a.getStudyProgram() : "";
                String spb = b.getStudyProgram() != null ? b.getStudyProgram() : "";
                cmp = spa.compareTo(spb);  // ASC on study program
                if (cmp != 0) return cmp;
                String cla = a.getCourseLevel() != null ? a.getCourseLevel() : "";
                String clb = b.getCourseLevel() != null ? b.getCourseLevel() : "";
                return cla.compareTo(clb);  // ASC on course level
            }
        });

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : filteredRuns) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", filteredRuns);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("selectedStatus", status != null ? status : "all");
        model.addAttribute("selectedScope", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs – create
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String showCreateCourseRun(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        prepareRunForm(model, course, ctx, user, null);

        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/create")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) Long instructorId,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(name = "weeks", required = false, defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false, defaultValue = "[]") String excludedWeeks,
                                  @RequestParam(name = "test_date_count", required = false, defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate status value
        String normalisedStatus = normalizeStatus(status);
        boolean isDemo = "demo".equalsIgnoreCase(normalisedStatus);

        // Validate semester if not Demo
        if (!isDemo && (semester != null && !semester.isBlank()) && !SEMESTER_PATTERN.matcher(semester.trim()).matches()) {
            prepareRunForm(model, course, ctx, user, null);
            model.addAttribute("title", title);
            model.addAttribute("semester", semester);
            model.addAttribute("studyProgram", studyProgram);
            model.addAttribute("courseLevel", courseLevel);
            model.addAttribute("instructorId", instructorId);
            model.addAttribute("status", normalisedStatus);
            model.addAttribute("startDate", startDate);
            model.addAttribute("endDate", endDate);
            model.addAttribute("weeks", weeks);
            model.addAttribute("excludedWeeks", excludedWeeks);
            model.addAttribute("testDateCount", testDateCount);
            model.addAttribute("errors", List.of(
                    "Semester must look like 2026-WS or 2026-SS."
));
            return "courses/course_run_form";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title.isBlank() ? "New Run" : title);
        run.setSemester(semsterTrim(semester));
        run.setStudyProgram(trim(studyProgram));
        run.setCourseLevel(trim(courseLevel));
        if (instructorId != null) {
            userRepository.findById(instructorId).ifPresent(run::setInstructor);
        }
        run.setStatus(normalisedStatus);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks > 0 ? weeks : 12);
        run.setExcludedWeeks(excludedWeeks != null && !excludedWeeks.isBlank() ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount >= 1 ? testDateCount : 6);

        System.out.println("DEBUG: Creating course run - title=" + run.getTitle() + ", status=" + run.getStatus() + ", semester=" + run.getSemester());

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage",
                messageSource.getMessage("message.runCreated", null, LocaleContextHolder.getLocale()));
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course runs – edit
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String showEditCourseRun(@PathVariable String slug,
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

        prepareRunForm(model, course, ctx, user, run);

        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/update")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) Long instructorId,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(name = "weeks", required = false, defaultValue = "12") int weeks,
                                  @RequestParam(name = "excluded_weeks", required = false, defaultValue = "[]") String excludedWeeks,
                                  @RequestParam(name = "test_date_count", required = false, defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseAndInstructorById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate status value
        String normalisedStatus = normalizeStatus(status);
        boolean isDemo = "demo".equalsIgnoreCase(normalisedStatus);

        // Validate semester if not Demo
        if (!isDemo && (semester != null && !semester.isBlank()) && !SEMESTER_PATTERN.matcher(semester.trim()).matches()) {
            prepareRunForm(model, course, ctx, user, run);
            model.addAttribute("title", title);
            model.addAttribute("semester", semester);
            model.addAttribute("studyProgram", studyProgram);
            model.addAttribute("courseLevel", courseLevel);
            model.addAttribute("instructorId", instructorId);
            model.addAttribute("status", normalisedStatus);
            model.addAttribute("startDate", startDate);
            model.addAttribute("endDate", endDate);
            model.addAttribute("weeks", weeks);
            model.addAttribute("excludedWeeks", excludedWeeks);
            model.addAttribute("testDateCount", testDateCount);
            model.addAttribute("errors", List.of(
                    "Semester must look like 2026-WS or 2026-SS."
));
            return "courses/course_run_form";
        }

        run.setTitle(title.isBlank() ? run.getTitle() : title);
        run.setSemester(semsterTrim(semester));
        run.setStudyProgram(trim(studyProgram));
        run.setCourseLevel(trim(courseLevel));
        if (instructorId != null) {
            userRepository.findById(instructorId).ifPresent(run::setInstructor);
        } else {
            run.setInstructor(null);
        }
        run.setStatus(normalisedStatus);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks > 0 ? weeks : 12);
        run.setExcludedWeeks(excludedWeeks != null && !excludedWeeks.isBlank() ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount >= 1 ? testDateCount : 6);

        courseRunRepository.save(run);

        redirectAttributes.addFlashAttribute("successMessage",
                messageSource.getMessage("message.runUpdated", null, LocaleContextHolder.getLocale()));
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run schedule (unchanged content, moved under run)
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
    // Course run – Test dates page (list of test dates for this run)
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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("currentUser", user);
        return "courses/course_run_test_dates";
    }

    // =========================================================================
    // Test date creation generation form (under run)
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
    // Export test date registrations (moved under run's testdates)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{testDateId}/export")
    public void exportTestDate(@PathVariable String slug,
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
    // Record test results (moved under run's testdates)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{testDateId}/results")
    public String testResultsForm(@PathVariable String slug,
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

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", testDate.getCourseRun());
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/courseruns/{runId}/testdates/{testDateId}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long testDateId,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        // Validate all scores first – reject submission if any value is outside 0-100.
        java.util.List<String> errors = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String scoreStr = params.get(prefix + "scorePercentage");
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    double val = Double.parseDouble(scoreStr.trim());
                    if (val < 0 || val > 100) {
                        errors.add("Score for " + reg.getUser().getDisplayName()
                                + " must be between 0 and 100 (got " + val + ").");
                    }
                } catch (NumberFormatException ex) {
                    errors.add("Invalid score value for " + reg.getUser().getDisplayName() + ": " + scoreStr.trim());
                }
            }
        }

        if (!errors.isEmpty()) {
            // Rebuild model and re-show form with error.
            Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
            for (TestRegistration reg : registrations) {
                testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
            }
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", testDate.getCourseRun());
            model.addAttribute("testDate", testDate);
            model.addAttribute("registrations", registrations);
            model.addAttribute("results", resultByRegistrationId);
            model.addAttribute("currentUser", user);
            model.addAttribute("scoreErrors", errors);
            return "courses/record_test_results";
        }

        // All valid – save results.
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

            String scoreStr = params.get(prefix + "scorePercentage");
            if (scoreStr != null && !scoreStr.isBlank()) {
                try {
                    result.setScorePercentage(Double.parseDouble(scoreStr.trim()));
                } catch (NumberFormatException ignored) {}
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
    // Form helpers
    // =========================================================================

    private void prepareRunForm(Model model, Course course, CourseContext ctx, User currentUser, CourseRun run) {
        // Instructor candidates: staff users + course instructors
        Set<Long> eligibleInstructorIds = new LinkedHashSet<>();
        List<User> candidates = new ArrayList<>();

        for (User u : userRepository.findAll()) {
            if (u.isStaff()) {
                eligibleInstructorIds.add(u.getId());
            }
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            eligibleInstructorIds.add(cu.getUser().getId());
        }

        // Build list of users, ordered by staff first then instructors, unique set
        LinkedHashSet<Long> seen = new LinkedHashSet<>();
        for (Long uid : eligibleInstructorIds) {
            userRepository.findById(uid).ifPresent(u -> {
                if (!seen.contains(u.getId())) {
                    seen.add(u.getId());
                    candidates.add(u);
                }
            });
        }

        model.addAttribute("course", course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("currentUser", currentUser);
        model.addAttribute("studyPrograms", STUDY_PROGRAMS);
        model.addAttribute("courseLevels", COURSE_LEVELS);
        model.addAttribute("statusOptions", new String[]{"active", "completed", "demo"});
        model.addAttribute("instructors", candidates);

        if (run != null) {
            model.addAttribute("run", run);
            model.addAttribute("isEdit", true);
            model.addAttribute("title", run.getTitle());
            model.addAttribute("semester", run.getSemester());
            model.addAttribute("studyProgram", run.getStudyProgram());
            model.addAttribute("courseLevel", run.getCourseLevel());
            model.addAttribute("instructorId", run.getInstructor() != null ? run.getInstructor().getId() : null);
            model.addAttribute("status", run.getStatus());
            model.addAttribute("startDate", run.getStartDate().toString());
            model.addAttribute("endDate", run.getEndDate().toString());
            model.addAttribute("weeks", run.getWeeks());
            model.addAttribute("excludedWeeks", run.getExcludedWeeks());
            model.addAttribute("testDateCount", run.getTestDateCount());
        } else {
            model.addAttribute("isEdit", false);
            // Defaults for create form
            model.addAttribute("status", "active");
            model.addAttribute("weeks", 12);
            model.addAttribute("excludedWeeks", "[]");
            model.addAttribute("testDateCount", 6);
        }
    }

    private String normalizeStatus(String status) {
        if (status == null || status.isBlank()) return "active";
        String s = status.trim().toLowerCase();
        return switch (s) {
            case "completed", "demo" -> s;
            default -> "active";
        };
    }

    private static String trim(String value) {
        if (value == null || value.isBlank()) return null;
        return value.trim();
    }

    private String semsterTrim(String semester) {
        // Allow null/blank for Demo runs; otherwise just normalize whitespace
        if (semester == null) return null;
        String s = semester.trim();
        return s.isEmpty() ? null : s;
    }
}
