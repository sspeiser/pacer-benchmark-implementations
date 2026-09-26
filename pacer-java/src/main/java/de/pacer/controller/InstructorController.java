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
        List<CourseRun> runs = courseRunRepository.findByCourseWithInstructorOrderByStartDate(course);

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
    // Course runs – LIST (spec 002)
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

        // Determine runs to show based on status filter and scope
        List<CourseRun> allRuns;
        if ("all".equalsIgnoreCase(status) || status == null) {
            allRuns = courseRunRepository.findByCourseWithInstructorOrderByStartDate(course);
        } else {
            allRuns = courseRunRepository.findByCourseWithInstructorAndOptionalStatus(course, status);
        }

        // Scope filtering: "my" shows runs assigned to the current user
        if ("my".equalsIgnoreCase(scope)) {
            allRuns = allRuns.stream()
                    .filter(run -> run.getInstructor() != null && run.getInstructor().getId().equals(user.getId()))
                    .toList();
        }

        // Sort: semester descending (nulls last), then study program ascending, then course level ascending
        List<CourseRun> sortedRuns = allRuns.stream()
                .sorted((a, b) -> {
                    int semCmp = compareSemesterDesc(a.getSemester(), b.getSemester());
                    if (semCmp != 0) return semCmp;
                    int spCmp = compareNullableAsc(a.getStudyProgram(), b.getStudyProgram());
                    if (spCmp != 0) return spCmp;
                    return compareNullableAsc(a.getCourseLevel(), b.getCourseLevel());
                })
                .toList();

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, List<TestDate>> testDatesByCourseRunId = new HashMap<>();
        for (CourseRun run : sortedRuns) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
            testDatesByCourseRunId.put(run.getId(), testDates);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", sortedRuns);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDatesByCourseRunId", testDatesByCourseRunId);
        model.addAttribute("selectedStatus", status != null ? status : "all");
        model.addAttribute("selectedScope", scope != null ? scope : "all");
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    private int compareSemesterDesc(String a, String b) {
        if (a == null && b == null) return 0;
        if (a == null) return 1; // nulls last
        if (b == null) return -1; // nulls last
        return b.compareTo(a); // descending
    }

    private int compareNullableAsc(String a, String b) {
        if (a == null && b == null) return 0;
        if (a == null) return 1; // nulls last
        if (b == null) return -1; // nulls last
        return a.compareTo(b);
    }

    // =========================================================================
    // Course runs – CREATE (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String showCreateForm(@PathVariable String slug,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        populateInstructorOptions(model, course, null);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", new CourseRun());
        model.addAttribute("weeks", 12);
        model.addAttribute("testDateCount", 6);
        model.addAttribute("excludedWeeksStr", "");
        model.addAttribute("currentUser", user);
        return "courses/courseruns/form";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(name = "study_program", required = false) String studyProgram,
                                  @RequestParam(name = "course_level", required = false) String courseLevel,
                                  @RequestParam(name = "instructor", required = false) Long instructorId,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false) String excludedWeeksRaw,
                                  @RequestParam(defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        String statusNorm = normalizeStatus(status);

        // Validate semester format (unless Demo status)
        boolean hasSemesterError = false;
        if (!"demo".equals(statusNorm)) {
            if (semester != null && !semester.isBlank() && !SEMESTER_PATTERN.matcher(semester).matches()) {
                model.addAttribute("errorSemester", "Semester must look like 2026-WS or 2026-SS.");
                hasSemesterError = true;
            }
        }

        if (hasSemesterError) {
            populateInstructorOptions(model, course, null);
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("currentUser", user);
            CourseRun run = new CourseRun();
            run.setTitle(title);
            run.setSemester(semester);
            run.setStudyProgram(studyProgram);
            run.setCourseLevel(courseLevel);
            if (instructorId != null) {
                userRepository.findById(instructorId).ifPresent(run::setInstructor);
            }
            run.setStatus(statusNorm);
            try {
                run.setStartDate(LocalDate.parse(startDate));
                run.setEndDate(LocalDate.parse(endDate));
            } catch (Exception e) {
                // dates kept empty on error
            }
            model.addAttribute("run", run);
            model.addAttribute("weeks", weeks);
            model.addAttribute("testDateCount", testDateCount);
            if (excludedWeeksRaw != null) model.addAttribute("excludedWeeksStr", excludedWeeksRaw);
            return "courses/courseruns/form";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        // Title is required by spec - keep trimmed value, or use original if trimming empties it
        String trimmedTitle = title.trim();
        run.setTitle(trimmedTitle.isEmpty() ? "Untitled" : trimmedTitle);
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        if (instructorId != null) {
            userRepository.findById(instructorId).ifPresent(run::setInstructor);
        }
        run.setStatus(statusNorm);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setTestDateCount(testDateCount);
        // Store excluded weeks as raw string (comma-separated) in create method
        run.setExcludedWeeks(excludedWeeksRaw != null && !excludedWeeksRaw.isBlank() ? excludedWeeksRaw : "[]");

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course runs – EDIT (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String showEditForm(@PathVariable String slug,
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

        List<Integer> excludedWeeksList = parseExcludedWeeks(run.getExcludedWeeks());

        populateInstructorOptions(model, course, run.getInstructor());
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("weeks", run.getWeeks());
        model.addAttribute("testDateCount", run.getTestDateCount());
        model.addAttribute("excludedWeeksStr", run.getExcludedWeeks() != null ? run.getExcludedWeeks() : "");
        model.addAttribute("currentUser", user);
        return "courses/courseruns/form";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false) String semester,
                                @RequestParam(name = "study_program", required = false) String studyProgram,
                                @RequestParam(name = "course_level", required = false) String courseLevel,
                                @RequestParam(name = "instructor", required = false) Long instructorId,
                                @RequestParam(defaultValue = "active") String status,
                                @RequestParam String startDate,
                                @RequestParam String endDate,
                                @RequestParam(defaultValue = "12") int weeks,
                                @RequestParam(required = false) String excludedWeeksRaw,
                                @RequestParam(defaultValue = "6") int testDateCount,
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

        String statusNorm = normalizeStatus(status);

        // Validate semester format (unless Demo status)
        boolean hasSemesterError = false;
        if (!"demo".equals(statusNorm)) {
            if (semester != null && !semester.isBlank() && !SEMESTER_PATTERN.matcher(semester).matches()) {
                model.addAttribute("errorSemester", "Semester must look like 2026-WS or 2026-SS.");
                hasSemesterError = true;
            }
        }

        if (hasSemesterError) {
            List<Integer> excludedWeeksList = parseExcludedWeeks(run.getExcludedWeeks());
            populateInstructorOptions(model, course, run.getInstructor());
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("currentUser", user);

            // Retain submitted values for re-display
            run.setTitle(title);
            run.setSemester(semester);
            run.setStudyProgram(studyProgram);
            run.setCourseLevel(courseLevel);
            if (instructorId != null) {
                userRepository.findById(instructorId).ifPresent(run::setInstructor);
            } else {
                run.setInstructor(null);
            }
            run.setStatus(statusNorm);
            try {
                run.setStartDate(LocalDate.parse(startDate));
                run.setEndDate(LocalDate.parse(endDate));
            } catch (Exception e) {
                // Keep existing dates if parse fails
            }
            model.addAttribute("run", run);
            model.addAttribute("weeks", weeks);
            model.addAttribute("testDateCount", testDateCount);
            if (excludedWeeksRaw != null) model.addAttribute("excludedWeeksStr", excludedWeeksRaw);
            else model.addAttribute("excludedWeeksStr", run.getExcludedWeeks());

            return "courses/courseruns/form";
        }

        run.setTitle(title.trim().isEmpty() ? "Untitled" : title.trim());
        run.setSemester(semester);
        run.setStudyProgram(studyProgram);
        run.setCourseLevel(courseLevel);
        if (instructorId != null) {
            userRepository.findById(instructorId).ifPresent(run::setInstructor);
        } else {
            run.setInstructor(null);
        }
        run.setStatus(statusNorm);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setTestDateCount(testDateCount);
        // Store excluded weeks as raw string for updated run  
        run.setExcludedWeeks(excludedWeeksRaw != null && !excludedWeeksRaw.isBlank() ? excludedWeeksRaw : "[]");

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run – SCHEDULE (moved under run's own address, spec 002)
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
    // Course run – TEST DATES (moved under run's own address, spec 002)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates")
    public String listTestDatesForRun(@PathVariable String slug,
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
            registrationCounts.put(td.getId(),
                    testRegistrationRepository.findByTestDateWithDetails(td).size());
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
    // Test date creation (reached from the run list, spec 002)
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
        requireInstructor(buildContext(user, course));

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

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

        testDateRepository.deleteByCourseRun(run);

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
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Record test results (relocated under run, spec R7)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{id}/results")
    public String testResultsForm(@PathVariable String slug,
                                  @PathVariable Long runId,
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
        model.addAttribute("runId", runId);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("currentUser", user);
        return "courses/record_test_results";
    }

    @PostMapping("/courseruns/{runId}/testdates/{id}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long runId,
                                    @PathVariable Long id,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        Map<Long, String> errorsByRegistration = new HashMap<>();
        boolean hasErrors = false;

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
                        errorsByRegistration.put(reg.getId(),
                                "Score must be between 0 and 100. Entered: " + percentageStr);
                        hasErrors = true;
                        continue;
                    }
                    result.setPercentage(value);
                } catch (NumberFormatException e) {
                    errorsByRegistration.put(reg.getId(),
                            "Invalid score format. Entered: " + percentageStr);
                    hasErrors = true;
                    continue;
                }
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

        if (hasErrors) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("runId", runId);
            model.addAttribute("testDate", testDate);
            model.addAttribute("registrations", registrations);
            model.addAttribute("errorsByRegistrationId", errorsByRegistration);

            Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
            for (TestRegistration reg : registrations) {
                testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
            }
            model.addAttribute("results", resultByRegistrationId);
            model.addAttribute("currentUser", user);
            return "courses/record_test_results";
        }

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/testdates/" + id + "/results";
    }

    // =========================================================================
    // Export test date registrations (relocated under run, spec 002)
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{id}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long runId,
                               @PathVariable Long id,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        requireInstructor(buildContext(user, course));

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + id + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Registered At,Attended,Percentage,Passed,Notes");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");
        for (TestRegistration reg : registrations) {
            TestResult result = testResultRepository.findByTestRegistration(reg).orElse(null);
            String attended = result != null ? (result.isAttended() ? "Yes" : "No") : "";
            String percentage = result != null && result.getPercentage() != null
                    ? String.valueOf(result.getPercentage()) : "";
            String passed = result != null && result.getPassed() != null
                    ? (result.getPassed() ? "Yes" : "No") : "";
            String notes = result != null ? escapeCsvField(result.getNotes()) : "";
            writer.printf("%s,%s,%s,%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    attended, percentage, passed, notes);
        }
    }

    private String escapeCsvField(String value) {
        if (value == null || value.isEmpty()) return "";
        if (value.contains(",") || value.contains("\"") || value.contains("\n")) {
            return "\"" + value.replace("\"", "\"\"") + "\"";
        }
        return value;
    }

    // =========================================================================
    // Helper methods
    // =========================================================================

    private String normalizeStatus(String status) {
        if (status == null) return "active";
        status = status.trim().toLowerCase();
        return switch (status) {
            case "completed" -> "completed";
            case "demo" -> "demo";
            default -> "active";
        };
    }

    @SuppressWarnings("unchecked")
    private void populateInstructorOptions(Model model, Course course, User assignedInstructor) {
        Set<User> candidates = new LinkedHashSet<>();

        // All staff users
        List<User> staffUsers = userRepository.findByIsStaffTrue();
        candidates.addAll(staffUsers);

        // All instructors of the course (who may or may not be staff)
        List<CourseUser> courseInstructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser cu : courseInstructors) {
            candidates.add(cu.getUser());
        }

        // Ensure the currently assigned instructor is always an option
        if (assignedInstructor != null && !candidates.contains(assignedInstructor)) {
            candidates.add(assignedInstructor);
        }

        model.addAttribute("instructorCandidates", new ArrayList<>(candidates));
    }

    private List<Integer> parseExcludedWeeks(String json) {
        if (json == null || json.isBlank() || "[]".equals(json)) {
            return Collections.emptyList();
        }
        try {
            String trimmed = json.trim().replaceAll("[\\[\\]]", "");
            if (trimmed.isEmpty()) return Collections.emptyList();
            return Arrays.stream(trimmed.split(","))
                    .map(String::trim)
                    .filter(s -> !s.isEmpty())
                    .map(Integer::parseInt)
                    .collect(Collectors.toList());
        } catch (Exception e) {
            return Collections.emptyList();
        }
    }
}
