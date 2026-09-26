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

    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");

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
        List<CourseRun> runs = courseRunRepository.findByCourseWithIdentitySort(course);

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
    // Course runs list — R3: shows all runs, filters by status and scope
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(defaultValue = "all") String statusFilter,
                                 @RequestParam(defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs;
        boolean isAllStatus = "all".equalsIgnoreCase(statusFilter);
        boolean isMyScope = "my".equalsIgnoreCase(scope);

        if (isMyScope && !isAllStatus) {
            // My runs filtered by status
            runs = courseRunRepository.findByCourseAndStatusAndInstructorWithIdentitySort(
                    course, statusFilter, user);
        } else if (isMyScope) {
            // All my runs, any status
            runs = courseRunRepository.findByCourseAndInstructorWithIdentitySort(course, user);
        } else if (!isAllStatus) {
            // All runs filtered by specific status
            runs = courseRunRepository.findByCourseAndStatusWithIdentitySort(course, statusFilter);
        } else {
            // All runs of the course, any status
            runs = courseRunRepository.findByCourseWithIdentitySort(course);
        }

        // Gather per-run data for the table
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
            testDateCounts.put(run.getId(), (long) testDates.size());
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

    // =========================================================================
    // Course run create — R4: ordinary in-application page
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String createRunForm(@PathVariable String slug,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<User> candidates = courseRunRepository.findInstructorCandidatesForCourse(course);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", new CourseRun());
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("currentUser", user);
        return "courses/create_course_run";
    }

    @PostMapping("/courseruns/new")
    public String createRun(@PathVariable String slug,
                            @RequestParam String title,
                            @RequestParam(required = false) String semester,
                            @RequestParam(required = false, name = "study_program") String studyProgram,
                            @RequestParam(required = false, name = "course_level") String courseLevel,
                            @RequestParam(name = "instructor", required = false) Long instructorId,
                            @RequestParam(defaultValue = "active") String status,
                            @RequestParam(name = "start_date") String startDate,
                            @RequestParam(name = "end_date") String endDate,
                            @RequestParam(defaultValue = "12") int weeks,
                            @RequestParam(name = "excluded_weeks", defaultValue = "[]") String excludedWeeks,
                            @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes,
                            Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format (unless Demo)
        String statusLower = status.toLowerCase();
        if (!"demo".equals(statusLower)) {
            if (semester != null && !semester.isBlank()) {
                if (!SEMESTER_PATTERN.matcher(semester).matches()) {
                    model.addAttribute("ctx", ctx);
                    model.addAttribute("course", course);
                    model.addAttribute("run", buildRunFromParams(title, semester, studyProgram, courseLevel, instructorId, status, startDate, endDate, weeks, excludedWeeks, testDateCount));
                    model.addAttribute("instructorCandidates", courseRunRepository.findInstructorCandidatesForCourse(course));
                    model.addAttribute("currentUser", user);
                    return "courses/create_course_run";
                }
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        if (semester != null && !semester.isBlank()) run.setSemester(semester);
        if (studyProgram != null && !studyProgram.isBlank()) run.setStudyProgram(studyProgram);
        if (courseLevel != null && !courseLevel.isBlank()) run.setCourseLevel(courseLevel);
        if (instructorId != null) {
            run.setInstructor(userRepository.findById(instructorId).orElse(null));
        }
        run.setStatus(statusLower);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks);
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run edit — R4: ordinary in-application page
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String editRunForm(@PathVariable String slug,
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

        // Ensure the currently assigned instructor is always among options
        List<User> candidates = courseRunRepository.findInstructorCandidatesForCourse(course);
        if (run.getInstructor() != null) {
            boolean hasCurrent = candidates.stream().anyMatch(u -> u.getId().equals(run.getInstructor().getId()));
            if (!hasCurrent) {
                candidates.add(0, run.getInstructor());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("currentUser", user);
        return "courses/edit_course_run";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String editRun(@PathVariable String slug,
                          @PathVariable Long id,
                          @RequestParam String title,
                          @RequestParam(required = false) String semester,
                          @RequestParam(required = false, name = "study_program") String studyProgram,
                          @RequestParam(required = false, name = "course_level") String courseLevel,
                          @RequestParam(name = "instructor", required = false) Long instructorId,
                          @RequestParam(defaultValue = "active") String status,
                          @RequestParam(name = "start_date") String startDate,
                          @RequestParam(name = "end_date") String endDate,
                          @RequestParam(defaultValue = "12") int weeks,
                          @RequestParam(name = "excluded_weeks", defaultValue = "[]") String excludedWeeks,
                          @RequestParam(name = "test_date_count", defaultValue = "6") int testDateCount,
                          @AuthenticationPrincipal UserDetails principal,
                          RedirectAttributes redirectAttributes,
                          Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate semester format (unless Demo)
        String statusLower = status.toLowerCase();
        if (!"demo".equals(statusLower)) {
            if (semester != null && !semester.isBlank()) {
                if (!SEMESTER_PATTERN.matcher(semester).matches()) {
                    List<User> candidates = courseRunRepository.findInstructorCandidatesForCourse(course);
                    model.addAttribute("ctx", ctx);
                    model.addAttribute("course", course);
                    model.addAttribute("run", run);
                    model.addAttribute("instructorCandidates", candidates);
                    model.addAttribute("currentUser", user);
                    return "courses/edit_course_run";
                }
            }
        }

        run.setTitle(title);
        if (semester != null && !semester.isBlank()) {
            run.setSemester(semester);
        } else {
            run.setSemester(null);
        }
        if (studyProgram != null && !studyProgram.isBlank()) {
            run.setStudyProgram(studyProgram);
        } else {
            run.setStudyProgram(null);
        }
        if (courseLevel != null && !courseLevel.isBlank()) {
            run.setCourseLevel(courseLevel);
        } else {
            run.setCourseLevel(null);
        }
        if (instructorId != null) {
            run.setInstructor(userRepository.findById(instructorId).orElse(null));
        } else {
            run.setInstructor(null);
        }
        run.setStatus(statusLower);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks);
        run.setTestDateCount(testDateCount);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run schedule — R5: reached from run's own address
    // URL: /courses/{slug}/instructor/courseruns/{id}/schedule/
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
    // Test date generation form — per-run (R5)
    // URL pattern: /courseruns/{id}/create-test-dates/ or inline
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
                                  @RequestParam String firstDate,
                                  @RequestParam String firstTime,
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/schedule";
    }

    // =========================================================================
    // Test dates list page — R5: under run's own address
    // URL: /courseruns/{id}/testdates/
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates")
    public String runTestDates(@PathVariable String slug,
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

        // Gather registration counts per test date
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
        return "courses/run_test_dates";
    }

    // =========================================================================
    // Export test date registrations — R5: reached via run's address
    // URL: /courseruns/{id}/testdates/{testDateId}/export
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{tdId}/export")
    public void exportTestDateFromRun(@PathVariable String slug,
                                      @PathVariable Long runId,
                                      @PathVariable Long tdId,
                                      @AuthenticationPrincipal UserDetails principal,
                                      HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(tdId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId())
                        && td.getCourseRun().getId().equals(runId))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + tdId + "_registrations.csv";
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
    // Record test results — R5: reached via run's address
    // URL: /courseruns/{id}/testdates/{testDateId}/results
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{tdId}/results")
    public String testResultsForm(@PathVariable String slug,
                                  @PathVariable Long runId,
                                  @PathVariable Long tdId,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(tdId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId())
                        && td.getCourseRun().getId().equals(runId))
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

    @PostMapping("/courseruns/{runId}/testdates/{tdId}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long runId,
                                    @PathVariable Long tdId,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(tdId)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId())
                        && td.getCourseRun().getId().equals(runId))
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
            Double percentageValue = null;
            if (percentageStr != null && !percentageStr.isBlank()) {
                try {
                    double parsed = Double.parseDouble(percentageStr.trim());
                    // Validate 0-100 range
                    if (parsed >= 0 && parsed <= 100) {
                        percentageValue = parsed;
                    } else {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100 (got {}).".formatted(parsed));
                    }
                } catch (NumberFormatException ignored) {}
            }
            if (percentageValue != null) {
                result.setPercentage(percentageValue);
            } else if (percentageStr != null && !percentageStr.isBlank()) {
                // User entered something invalid, but don't clear existing value
                redirectAttributes.addFlashAttribute("errorMessage",
                        "Score was not a valid number or outside 0-100 range.");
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/testdates/" + tdId + "/results";
    }

    // =========================================================================
    // Legacy test-dates routes (kept for compatibility, redirecting to new paths)
    // The old URL structure was: /instructor/test-dates/{id}/...
    // Now we have the relocated versions under courseruns/{id}/testdates/
    // We keep these but redirect to new locations when possible.
    // =========================================================================

    @GetMapping("/test-dates/{id}/export")
    public String exportTestDateLegacy(@PathVariable String slug,
                                       @PathVariable Long id) {
        // Find the test date and redirect to new URL
        TestDate td = testDateRepository.findWithCourseRunById(id).orElse(null);
        if (td != null) {
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + td.getCourseRun().getId() + "/testdates/" + id + "/export";
        }
        throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Test date not found");
    }

    @GetMapping("/test-dates/{id}/results")
    public String testResultsLegacy(@PathVariable String slug,
                                    @PathVariable Long id) {
        TestDate td = testDateRepository.findWithCourseRunById(id).orElse(null);
        if (td != null) {
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + td.getCourseRun().getId() + "/testdates/" + id + "/results";
        }
        throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Test date not found");
    }

    // =========================================================================
    // Helper: build run from form params (for error handling on create)
    // =========================================================================

    private CourseRun buildRunFromParams(String title, String semester,
                                          String studyProgram, String courseLevel,
                                          Long instructorId, String status,
                                          String startDate, String endDate,
                                          int weeks, String excludedWeeks,
                                          int testDateCount) {
        CourseRun run = new CourseRun();
        run.setTitle(title);
        if (semester != null && !semester.isBlank()) run.setSemester(semester);
        if (studyProgram != null && !studyProgram.isBlank()) run.setStudyProgram(studyProgram);
        if (courseLevel != null && !courseLevel.isBlank()) run.setCourseLevel(courseLevel);
        if (instructorId != null) {
            // Can't easily resolve without repo here, leave for the form re-render
        }
        run.setStatus(status.toLowerCase());
        try {
            run.setStartDate(LocalDate.parse(startDate));
        } catch (Exception ignored) {}
        try {
            run.setEndDate(LocalDate.parse(endDate));
        } catch (Exception ignored) {}
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks);
        run.setTestDateCount(testDateCount);
        return run;
    }
}
