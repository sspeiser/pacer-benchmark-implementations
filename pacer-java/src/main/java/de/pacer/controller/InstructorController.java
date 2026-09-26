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

    /** Build instructor candidates: every staff user + every course instructor */
    private Set<User> buildInstructorCandidates(Course course, User currentInstructor) {
        Set<User> candidates = new LinkedHashSet<>();
        // All staff users
        for (User u : userRepository.findByIsStaffTrue()) {
            candidates.add(u);
        }
        // All instructors of this course
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            candidates.add(cu.getUser());
        }
        // Ensure the currently assigned instructor (if any) is always an option
        if (currentInstructor != null) {
            candidates.add(currentInstructor);
        }
        return candidates;
    }

    /** Validate semester format: must match ^\d{4}-(SS|WS)$ */
    private boolean isValidSemester(String semester) {
        if (semester == null || semester.isBlank()) return true; // allow empty = unset
        return semester.matches("\\d{4}-(SS|WS)");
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
    // Course runs – LIST with filtering/sorting
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false) String status,
                                 @RequestParam(defaultValue = "allruns") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Determine which runs to show based on status filter and scope
        List<CourseRun> runs;
        if ("myruns".equals(scope) && user != null) {
            if (status != null && !status.isEmpty()) {
                runs = courseRunRepository.findByCourseAndStatusAndInstructor(course.getId(), status.toLowerCase(), user.getId());
            } else {
                runs = courseRunRepository.findByCourseAndInstructorWithSort(course.getId(), user.getId());
            }
        } else {
            if (status != null && !status.isEmpty()) {
                runs = courseRunRepository.findByCourseAndStatusWithSort(course.getId(), status.toLowerCase());
            } else {
                runs = courseRunRepository.findByCourseWithSortAndInstructor(course.getId());
            }
        }

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), (int) testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("currentUser", user);
        model.addAttribute("selectedStatus", status != null && !status.isEmpty() ? status.toLowerCase() : "all");
        model.addAttribute("selectedScope", scope);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course runs – CREATE form (GET) & handler (POST)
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
        run.setStatus("active");
        run.setWeeks(12);
        run.setExcludedWeeks("[]");
        run.setTestDateCount(6);
        run.setEnrollmentOpen(true);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", buildInstructorCandidates(course, null));
        model.addAttribute("currentUser", user);
        return "courses/courserun_create";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String study_program,
                                  @RequestParam(required = false) String course_level,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(required = false, defaultValue = "active") String status,
                                  @RequestParam(required = false) String start_date,
                                  @RequestParam(required = false) String end_date,
                                  @RequestParam(required = false, defaultValue = "12") int weeks,
                                  @RequestParam(required = false, defaultValue = "[]") String excludedWeeks,
                                  @RequestParam(required = false, defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format unless status is demo
        if (status != null && !"demo".equalsIgnoreCase(status)) {
            if (!isValidSemester(semester)) {
                // Re-render form with error
                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                CourseRun run = buildCourseRunFromRequest(title, semester, study_program, course_level,
                        instructor, status, start_date, end_date, weeks, excludedWeeks, testDateCount, course);
                model.addAttribute("run", run);
                model.addAttribute("instructorCandidates", buildInstructorCandidates(course,
                        parseInstructorId(instructor)));
                model.addAttribute("currentUser", user);
                model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                return "courses/courserun_create";
            }
        }

        // Validate title
        if (title == null || title.isBlank()) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            CourseRun run = buildCourseRunFromRequest(title, semester, study_program, course_level,
                    instructor, status, start_date, end_date, weeks, excludedWeeks, testDateCount, course);
            model.addAttribute("run", run);
            model.addAttribute("instructorCandidates", buildInstructorCandidates(course,
                    parseInstructorId(instructor)));
            model.addAttribute("currentUser", user);
            model.addAttribute("errorMessage", "Title is required.");
            return "courses/courserun_create";
        }

        CourseRun run = buildCourseRunFromRequest(title, semester, study_program, course_level,
                instructor, status, start_date, end_date, weeks, excludedWeeks, testDateCount, course);

        // Set instructor
        if (instructor != null && !instructor.isEmpty()) {
            userRepository.findById(Long.parseLong(instructor)).ifPresent(run::setInstructor);
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    private Optional<User> getInstructorById(Long id) {
        if (id == null) return Optional.empty();
        return userRepository.findById(id);
    }

    private User parseInstructorId(String instructorIdStr) {
        if (instructorIdStr == null || instructorIdStr.isBlank()) return null;
        try {
            Long id = Long.parseLong(instructorIdStr);
            return userRepository.findById(id).orElse(null);
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private CourseRun buildCourseRunFromRequest(String title, String semester, String studyProgram,
                                                String courseLevel, String instructorIdStr, String status,
                                                String startDateStr, String endDateStr, int weeks,
                                                String excludedWeeks, int testDateCount, Course course) {
        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        run.setStatus(status != null && !status.isBlank() ? status.toLowerCase() : "active");
        if (startDateStr != null && !startDateStr.isBlank()) {
            run.setStartDate(LocalDate.parse(startDateStr));
        }
        if (endDateStr != null && !endDateStr.isBlank()) {
            run.setEndDate(LocalDate.parse(endDateStr));
        }
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks != null ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount);
        return run;
    }

    // =========================================================================
    // Course runs – EDIT form (GET) & handler (POST)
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

        CourseRun run = courseRunRepository.findById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        User currentInstructor = run.getInstructor();
        try {
            if (currentInstructor != null && currentInstructor.getId() == null) {
                // Force lazy load
                currentInstructor.getDisplayName();
            }
        } catch (Exception e) {}
        model.addAttribute("instructorCandidates", buildInstructorCandidates(course, run.getInstructor()));
        model.addAttribute("currentUser", user);
        return "courses/courserun_edit";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false) String semester,
                                @RequestParam(required = false) String study_program,
                                @RequestParam(required = false) String course_level,
                                @RequestParam(required = false) String instructor,
                                @RequestParam(required = false, defaultValue = "active") String status,
                                @RequestParam String start_date,
                                @RequestParam String end_date,
                                @RequestParam int weeks,
                                @RequestParam(defaultValue = "[]") String excludedWeeks,
                                @RequestParam int testDateCount,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun existing = courseRunRepository.findById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Validate semester format unless status is demo
        if (status != null && !"demo".equalsIgnoreCase(status)) {
            if (!isValidSemester(semester)) {
                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                model.addAttribute("run", existing);
                model.addAttribute("instructorCandidates", buildInstructorCandidates(course, existing.getInstructor()));
                model.addAttribute("currentUser", user);
                model.addAttribute("errorMessage", "Semester must look like 2026-WS or 2026-SS.");
                return "courses/courserun_edit";
            }
        }

        // Validate title
        if (title == null || title.isBlank()) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", existing);
            model.addAttribute("instructorCandidates", buildInstructorCandidates(course, existing.getInstructor()));
            model.addAttribute("currentUser", user);
            model.addAttribute("errorMessage", "Title is required.");
            return "courses/courserun_edit";
        }

        // Apply changes
        existing.setTitle(title);
        existing.setSemester(semester != null && !semester.isBlank() ? semester : null);
        existing.setStudyProgram(study_program != null && !study_program.isBlank() ? study_program : null);
        existing.setCourseLevel(course_level != null && !course_level.isBlank() ? course_level : null);
        existing.setStatus(status != null && !status.isBlank() ? status.toLowerCase() : "active");
        if (start_date != null && !start_date.isBlank()) {
            existing.setStartDate(LocalDate.parse(start_date));
        }
        if (end_date != null && !end_date.isBlank()) {
            existing.setEndDate(LocalDate.parse(end_date));
        }
        existing.setWeeks(weeks);
        existing.setExcludedWeeks(excludedWeeks);  // Keep as passed
        existing.setTestDateCount(testDateCount);

        // Instructor handling
        if (instructor != null && !instructor.isEmpty()) {
            userRepository.findById(Long.parseLong(instructor)).ifPresent(existing::setInstructor);
        } else {
            existing.setInstructor(null);
        }

        courseRunRepository.save(existing);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run schedule (per-run)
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
                    double score = Double.parseDouble(scoreStr.trim());
                    // Validate 0-100 range
                    if (score < 0 || score > 100) {
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Score must be between 0 and 100. Got: " + scoreStr);
                        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
                    }
                    result.setPercentage(score);
                } catch (NumberFormatException e) {
                    // Invalid number, leave unchanged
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

        redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
