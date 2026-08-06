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

    /** Semester format: year-SS or year-WS (e.g. 2026-WS). */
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

    /** Resolve a course run by id, ensuring it belongs to the given course. */
    private CourseRun resolveCourseRun(Course course, Long id) {
        return courseRunRepository.findWithCourseById(id)
                .stream()
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .findFirst()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Course run not found"));
    }

    /** Validate semester format: `^\d{4}-(SS|WS)$`. Returns error message or null. */
    private String validateSemester(String semester) {
        if (semester == null || semester.isBlank() || !SEMESTER_PATTERN.matcher(semester).matches()) {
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
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        long participantCount = courseUserRepository.findByCourseAndIsParticipantTrue(course).size();
        long pendingRequests = accessRequestRepository.findByCourseOrderByRequestedAt(course).size();
        List<CourseRun> runs = courseRunRepository.findByCourseSorted(course);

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
    // Course runs - list with filters and table view
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false) String statusFilter,
                                 @RequestParam(required = false) String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Build query based on filters
        List<CourseRun> runs;
        String effectiveStatusFilter = (statusFilter != null && !statusFilter.isBlank()) ? statusFilter : "all";
        String effectiveScope = (scope != null && !scope.isBlank()) ? scope : "all-runs";

        if ("my-runs".equals(effectiveScope) && ctx.canInstruct()) {
            // My runs: filter by assigned instructor
            if ("active".equalsIgnoreCase(effectiveStatusFilter)) {
                runs = courseRunRepository.findByCourseAndAssignedInstructorAndStatusSorted(course, user, CourseRunStatus.ACTIVE);
            } else if ("completed".equalsIgnoreCase(effectiveStatusFilter)) {
                runs = courseRunRepository.findByCourseAndAssignedInstructorAndStatusSorted(course, user, CourseRunStatus.COMPLETED);
            } else if ("demo".equalsIgnoreCase(effectiveStatusFilter)) {
                runs = courseRunRepository.findByCourseAndAssignedInstructorAndStatusSorted(course, user, CourseRunStatus.DEMO);
            } else {
                runs = courseRunRepository.findByCourseAndAssignedInstructor(course, user);
            }
        } else {
            // All runs
            if ("active".equalsIgnoreCase(effectiveStatusFilter)) {
                runs = courseRunRepository.findByCourseAndStatusSorted(course, CourseRunStatus.ACTIVE);
            } else if ("completed".equalsIgnoreCase(effectiveStatusFilter)) {
                runs = courseRunRepository.findByCourseAndStatusSorted(course, CourseRunStatus.COMPLETED);
            } else if ("demo".equalsIgnoreCase(effectiveStatusFilter)) {
                runs = courseRunRepository.findByCourseAndStatusSorted(course, CourseRunStatus.DEMO);
            } else {
                runs = courseRunRepository.findByCourseSorted(course);
            }
        }

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("currentStatusFilter", effectiveStatusFilter);
        model.addAttribute("currentScope", effectiveScope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run - create form
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String createCourseRunForm(@PathVariable String slug,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Build instructor candidates: all staff users + all course instructors
        List<User> instructorCandidates = new ArrayList<>();
        
        // Get all staff users
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) {
                instructorCandidates.add(u);
            }
        }
        
        // Get course instructors
        List<CourseUser> courseInstructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser ci : courseInstructors) {
            if (!instructorCandidates.contains(ci.getUser())) {
                instructorCandidates.add(ci.getUser());
            }
        }

        // Sort candidates by username for consistent ordering
        instructorCandidates.sort(Comparator.comparing(User::getUsername));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", new CourseRun());
        model.addAttribute("instructorCandidates", instructorCandidates);
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("statuses", CourseRunStatus.values());
        model.addAttribute("currentUser", user);
        return "courses/courserun_form";
    }

    @PostMapping("/courseruns")
    @Transactional
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) Long instructor,
                                  @RequestParam(defaultValue = "active") String statusParam,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(name = "weeks", required = false, defaultValue = "12") int weeks,
                                  @RequestParam(name = "excludedWeeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "testDateCount", required = false, defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Parse status
        CourseRunStatus status = CourseRunStatus.fromLower(statusParam);
        if (status == null) {
            status = CourseRunStatus.ACTIVE;
        }

        // Validate semester format unless Demo
        String semesterError = null;
        if (!CourseRunStatus.DEMO.equals(status)) {
            semesterError = validateSemester(semester);
        }

        if (semesterError != null) {
            // Rebuild form with error
            List<User> instructorCandidates = new ArrayList<>();
            for (User u : userRepository.findAll()) {
                if (u.isStaff()) instructorCandidates.add(u);
            }
            for (CourseUser ci : courseUserRepository.findInstructorsByCourse(course)) {
                if (!instructorCandidates.contains(ci.getUser())) instructorCandidates.add(ci.getUser());
            }
            instructorCandidates.sort(Comparator.comparing(User::getUsername));

            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", new CourseRun());
            model.addAttribute("instructorCandidates", instructorCandidates);
            model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
            model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
            model.addAttribute("statuses", CourseRunStatus.values());
            model.addAttribute("currentUser", user);

            // Pass form values back
            model.addAttribute("formTitle", title);
            model.addAttribute("formSemester", semester);
            model.addAttribute("formStudyProgram", studyProgram);
            model.addAttribute("formCourseLevel", courseLevel);
            model.addAttribute("formInstructor", instructor);
            model.addAttribute("formStatus", statusParam);
            model.addAttribute("formStartDate", startDate);
            model.addAttribute("formEndDate", endDate);
            model.addAttribute("errorField", "semester");
            model.addAttribute("errorMessage", semesterError);

            return "courses/courserun_form";
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks <= 0 ? 12 : weeks);
        run.setExcludedWeeks(excludedWeeks != null && !excludedWeeks.isBlank() ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount <= 0 ? 6 : testDateCount);

        if (instructor != null) {
            User inst = userRepository.findById(instructor).orElse(null);
            run.setAssignedInstructor(inst);
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run - edit form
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

        CourseRun run = resolveCourseRun(course, id);

        // Build instructor candidates: all staff users + all course instructors
        List<User> instructorCandidates = new ArrayList<>();
        
        // Get all staff users
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) {
                instructorCandidates.add(u);
            }
        }
        
        // Get course instructors
        List<CourseUser> courseInstructors = courseUserRepository.findInstructorsByCourse(course);
        for (CourseUser ci : courseInstructors) {
            if (!instructorCandidates.contains(ci.getUser())) {
                instructorCandidates.add(ci.getUser());
            }
        }

        // Ensure current assigned instructor is always an option even if they've lost staff/instructor role
        if (run.getAssignedInstructor() != null && !instructorCandidates.contains(run.getAssignedInstructor())) {
            instructorCandidates.add(run.getAssignedInstructor());
        }

        // Sort candidates by username for consistent ordering
        instructorCandidates.sort(Comparator.comparing(User::getUsername));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", instructorCandidates);
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("statuses", CourseRunStatus.values());
        model.addAttribute("currentUser", user);
        return "courses/courserun_edit_form";
    }

    @PostMapping("/courseruns/{id}")
    @Transactional
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) Long instructor,
                                  @RequestParam(defaultValue = "active") String statusParam,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(name = "weeks", required = false, defaultValue = "12") int weeks,
                                  @RequestParam(name = "excludedWeeks", required = false) String excludedWeeks,
                                  @RequestParam(name = "testDateCount", required = false, defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveCourseRun(course, id);

        // Parse status
        CourseRunStatus status = CourseRunStatus.fromLower(statusParam);
        if (status == null) {
            status = CourseRunStatus.ACTIVE;
        }

        // Validate semester format unless Demo
        String semesterError = null;
        if (!CourseRunStatus.DEMO.equals(status)) {
            semesterError = validateSemester(semester);
        }

        if (semesterError != null) {
            // Rebuild form with error
            List<User> instructorCandidates = new ArrayList<>();
            for (User u : userRepository.findAll()) {
                if (u.isStaff()) instructorCandidates.add(u);
            }
            for (CourseUser ci : courseUserRepository.findInstructorsByCourse(course)) {
                if (!instructorCandidates.contains(ci.getUser())) instructorCandidates.add(ci.getUser());
            }
            if (run.getAssignedInstructor() != null && !instructorCandidates.contains(run.getAssignedInstructor())) {
                instructorCandidates.add(run.getAssignedInstructor());
            }
            instructorCandidates.sort(Comparator.comparing(User::getUsername));

            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", run);
            model.addAttribute("instructorCandidates", instructorCandidates);
            model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
            model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
            model.addAttribute("statuses", CourseRunStatus.values());
            model.addAttribute("currentUser", user);
            model.addAttribute("errorField", "semester");
            model.addAttribute("errorMessage", semesterError);

            return "courses/courserun_edit_form";
        }

        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(startDate));
        run.setEndDate(LocalDate.parse(endDate));
        run.setWeeks(weeks <= 0 ? 12 : weeks);
        run.setExcludedWeeks(excludedWeeks != null && !excludedWeeks.isBlank() ? excludedWeeks : "[]");
        run.setTestDateCount(testDateCount <= 0 ? 6 : testDateCount);

        if (instructor != null && instructor > 0) {
            User inst = userRepository.findById(instructor).orElse(null);
            run.setAssignedInstructor(inst);
        } else {
            run.setAssignedInstructor(null);
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Test date management (now under run's own address)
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

        CourseRun run = resolveCourseRun(course, id);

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

    @GetMapping("/courseruns/{id}/testdates")
    public String courseRunTestDates(@PathVariable String slug,
                                     @PathVariable Long id,
                                     @AuthenticationPrincipal UserDetails principal,
                                     Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveCourseRun(course, id);

        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);

        // Build registration info for each test date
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

    @GetMapping("/courseruns/{id}/create-test-dates")
    public String createTestDatesForm(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveCourseRun(course, id);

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
                                  @RequestParam(defaultValue = "2") int interval,
                                  @RequestParam(required = false) Integer number_of_tests,
                                  @RequestParam(required = false) String skipDates,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = resolveCourseRun(course, id);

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
        int count = (number_of_tests != null && number_of_tests > 0) ? number_of_tests : run.getTestDateCount();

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
            current = current.plusWeeks(interval);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    // =========================================================================
    // Test date results (relocated under run's own address)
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
                .filter(td -> td.getCourseRun().getId().equals(runId) && td.getCourseRun().getCourse().getId().equals(course.getId()))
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
                                    Model model,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(tdId)
                .filter(td -> td.getCourseRun().getId().equals(runId) && td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);
        boolean valid = true;
        String validationError = null;
        Map<Long, TestResult> existingResults = new HashMap<>();

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            TestResult existing = testResultRepository.findByTestRegistration(reg).orElse(null);
            existingResults.put(reg.getId(), existing);

            // Validate percentage input (0-100)
            String pctStr = params.get(prefix + "percentage");
            if (pctStr != null && !pctStr.isBlank()) {
                try {
                    Double pct = Double.parseDouble(pctStr.trim());
                    if (pct < 0 || pct > 100) {
                        valid = false;
                        validationError = "Score must be between 0 and 100. Got " + pctStr.trim();
                        break;
                    }
                } catch (NumberFormatException e) {
                    valid = false;
                    validationError = "Invalid score value: " + pctStr.trim();
                    break;
                }
            }
        }

        if (!valid) {
            Map<Long, TestResult> resultByRegistrationId = new HashMap<>();
            for (TestRegistration reg : registrations) {
                testResultRepository.findByTestRegistration(reg).ifPresent(r -> resultByRegistrationId.put(reg.getId(), r));
            }
            // Re-read params to repopulate form values
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("run", testDate.getCourseRun());
            model.addAttribute("testDate", testDate);
            model.addAttribute("registrations", registrations);
            model.addAttribute("results", resultByRegistrationId);
            model.addAttribute("currentUser", user);
            model.addAttribute("formParams", params);
            model.addAttribute("errorMessage", validationError);
            return "courses/record_test_results";
        }

        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            if (attendedStr == null) continue;

            TestResult result = existingResults.getOrDefault(reg.getId(), new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            String pctStr = params.get(prefix + "percentage");
            if (pctStr != null && !pctStr.isBlank()) {
                try {
                    result.setPercentage(Double.parseDouble(pctStr.trim()));
                } catch (NumberFormatException ignored) {
                    // already validated above, but set null on parse failure
                    result.setPercentage(null);
                }
            } else {
                // If no score provided, keep existing value or clear it
                if (existingResults.get(reg.getId()) == null) {
                    result.setPercentage(null);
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + runId + "/testdates/" + tdId + "/results";
    }

    // =========================================================================
    // Export test date registrations
    // =========================================================================

    @GetMapping("/courseruns/{runId}/testdates/{tdId}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long runId,
                               @PathVariable Long tdId,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(tdId)
                .filter(td -> td.getCourseRun().getId().equals(runId) && td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<TestRegistration> registrations = testRegistrationRepository.findByTestDateWithDetails(testDate);

        response.setContentType("text/csv");
        String filename = "testdate_" + tdId + "_registrations.csv";
        response.setHeader("Content-Disposition", "attachment; filename=\"" + filename + "\"");
        PrintWriter writer = response.getWriter();
        writer.println("Name,Email,Test,Attended,Percentage Score,Passed,Notes,Registered At");
        DateTimeFormatter fmt = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm");

        for (TestRegistration reg : registrations) {
            var resultOpt = testResultRepository.findByTestRegistration(reg);
            TestResult res;
            String attendedStr, pctStr, passedStr, notesStr;
            if (resultOpt.isPresent()) {
                res = resultOpt.get();
                attendedStr = Boolean.toString(res.isAttended());
                pctStr = res.getPercentage() != null ? Double.toString(res.getPercentage()) : "";
                passedStr = res.getPassed() != null ? (res.getPassed() ? "Passed" : "Failed") : "";
                notesStr = escapeCsv(res.getNotes());
            } else {
                attendedStr = "";
                pctStr = "";
                passedStr = "";
                notesStr = "";
            }

            writer.printf("%s,%s,%s,%s,%s,%s,%s,%s%n",
                    escapeCsv(reg.getUser().getDisplayName()),
                    escapeCsv(reg.getUser().getEmail()),
                    escapeCsv(reg.getTest().getTitle()),
                    attendedStr, pctStr, passedStr, notesStr,
                    reg.getRegisteredAt().format(fmt));
        }
    }

    /** Escape a CSV field value by quoting if it contains special characters. */
    private String escapeCsv(String value) {
        if (value == null || !value.contains(",") && !value.contains("\"") && !value.contains("\n")) {
            return value != null ? value : "";
        }
        return "\"" + value.replace("\"", "\"\"") + "\"";
    }

    // Keep old endpoints for backward compatibility - redirect to new locations
    @GetMapping("/test-dates/{id}/results")
    public String testResultsFormRedirect(@PathVariable String slug,
                                          @PathVariable Long id,
                                          @AuthenticationPrincipal UserDetails principal) {
        // Redirect to new location if we can find the course run
        TestDate testDate = testDateRepository.findWithCourseRunById(id).orElse(null);
        if (testDate != null) {
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() +
                    "/testdates/" + id + "/results";
        }
        throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Test date not found");
    }

    @GetMapping("/test-dates/{id}/export")
    public String exportTestDateRedirect(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @AuthenticationPrincipal UserDetails principal) {
        TestDate testDate = testDateRepository.findWithCourseRunById(id).orElse(null);
        if (testDate != null) {
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + testDate.getCourseRun().getId() +
                    "/testdates/" + id + "/export";
        }
        throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Test date not found");
    }

    // =========================================================================
    // Handle form parameter name changes (name -> name) compatibility
    // Map old firstDate/firstTime to new first_date/first_time
    // =========================================================================

    @PostMapping("/courseruns/{id}/create-test-dates-old")
    @Deprecated
    public String createTestDatesOld(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @RequestParam String firstDate,
                                      @RequestParam String firstTime,
                                      @RequestParam(name = "interval", defaultValue = "2") int intervalWeeks,
                                      @RequestParam(name = "number_of_tests", required = false) Integer numberOfTests,
                                      @RequestParam(required = false) String skipDates,
                                      @AuthenticationPrincipal UserDetails principal,
                                      RedirectAttributes redirectAttributes) {
        // Delegate to the new method with remapped params
        return createTestDates(
                slug, id, firstDate, firstTime, intervalWeeks, numberOfTests, skipDates,
                principal, redirectAttributes);
    }
}
