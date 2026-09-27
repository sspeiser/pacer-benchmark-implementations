package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.*;
import de.pacer.service.ProgressService;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.stereotype.Controller;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;
import org.springframework.validation.BindingResult;
import org.springframework.web.bind.WebDataBinder;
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

    /** Build the list of candidates for instructor select: all staff users + course instructors */
    private List<User> buildInstructorCandidates(Course course) {
        Set<Long> candidateIds = new LinkedHashSet<>();
        // All staff users
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) candidateIds.add(u.getId());
        }
        // Course instructors
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            candidateIds.add(cu.getUser().getId());
        }
        return new ArrayList<>();
    }

    /** Semester format regex: 4-digit year followed by hyphen then SS or WS */
    private static final java.util.regex.Pattern SEMESTER_PATTERN = 
            java.util.regex.Pattern.compile("^\\d{4}-(SS|WS)$");

    private String validateSemester(String semester, String status) {
        // Demo runs are exempt from the format rule
        if ("demo".equalsIgnoreCase(status)) return null;
        if (semester == null || semester.isBlank()) return null;
        if (!SEMESTER_PATTERN.matcher(semester).matches()) {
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
        var ctx = buildContext(user, course);
        requireInstructor(ctx);

        long participantCount = courseUserRepository.findByCourseAndIsParticipantTrue(course).size();
        long pendingRequests = accessRequestRepository.findByCourseOrderByRequestedAt(course).size();
        List<CourseRun> runs = courseRunRepository.findByCourseWithInstructorOrderByIdentity(course);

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
                                      jakarta.servlet.http.HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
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
        var ctx = buildContext(user, course);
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
        var ctx = buildContext(user, course);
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
        var ctx = buildContext(user, course);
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
        var ctx = buildContext(user, course);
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
        var ctx = buildContext(user, course);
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
        var ctx = buildContext(user, course);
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
    // Course runs list (spec 002)
    // =========================================================================

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false, defaultValue = "all") String statusFilter,
                                 @RequestParam(required = false, defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs;
        
        // Apply filters
        boolean filterByStatus = !"all".equalsIgnoreCase(statusFilter);
        boolean filterByMyRuns = "my".equalsIgnoreCase(scope);
        
        if (filterByStatus && filterByMyRuns) {
            runs = courseRunRepository.findByCourseAndStatusAndInstructor(course, statusFilter, user);
        } else if (filterByStatus) {
            runs = courseRunRepository.findByCourseAndStatusWithInstructor(course, statusFilter);
        } else if (filterByMyRuns) {
            runs = courseRunRepository.findByCourseAndInstructorWithInstructor(course, user);
        } else {
            runs = courseRunRepository.findByCourseWithInstructorOrderByIdentity(course);
        }

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, List<TestDate>> testDatesByCourseRunId = new HashMap<>();
        
        for (CourseRun run : runs) {
            long enrollCount = courseRunEnrollmentRepository.countByCourseRun(run);
            enrollmentCounts.put(run.getId(), enrollCount);
            List<TestDate> tds = testDateRepository.findByCourseRunOrderByScheduledAt(run);
            testDatesByCourseRunId.put(run.getId(), tds);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDatesByCourseRunId", testDatesByCourseRunId);
        model.addAttribute("currentUser", user);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run CREATE form (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/new")
    public String showCreateCourseRunForm(@PathVariable String slug,
                                          @AuthenticationPrincipal UserDetails principal,
                                          Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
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
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("statuses", List.of("active", "completed", "demo"));
        model.addAttribute("isEdit", false);
        model.addAttribute("pageTitle", "Create course run");
        
        // Build instructor candidates
        Set<Long> candidateIds = new LinkedHashSet<>();
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) candidateIds.add(u.getId());
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            candidateIds.add(cu.getUser().getId());
        }
        List<User> instructorCandidates = new ArrayList<>();
        for (Long uid : candidateIds) {
            userRepository.findById(uid).ifPresent(instructorCandidates::add);
        }
        model.addAttribute("instructorCandidates", instructorCandidates);

        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false, defaultValue = "[]") String excludedWeeks,
                                  @RequestParam(defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format (unless demo)
        String semError = validateSemester(semester, status);
        if (semError != null) {
            redirectAttributes.addFlashAttribute("errorMessage", semError);
            redirectAttributes.addFlashAttribute("title", title);
            redirectAttributes.addFlashAttribute("semester", semester);
            redirectAttributes.addFlashAttribute("studyProgram", studyProgram);
            redirectAttributes.addFlashAttribute("courseLevel", courseLevel);
            redirectAttributes.addFlashAttribute("instructor", instructor);
            redirectAttributes.addFlashAttribute("status", status);
            redirectAttributes.addFlashAttribute("startDate", startDate);
            redirectAttributes.addFlashAttribute("endDate", endDate);
            redirectAttributes.addFlashAttribute("weeks", weeks);
            redirectAttributes.addFlashAttribute("excludedWeeks", excludedWeeks);
            redirectAttributes.addFlashAttribute("testDateCount", testDateCount);

            // Rebuild instructor candidates for the form
            Set<Long> candidateIds = new LinkedHashSet<>();
            for (User u : userRepository.findAll()) {
                if (u.isStaff()) candidateIds.add(u.getId());
            }
            for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
                candidateIds.add(cu.getUser().getId());
            }
            List<User> instructorCandidates = new ArrayList<>();
            for (Long uid : candidateIds) {
                userRepository.findById(uid).ifPresent(instructorCandidates::add);
            }
            redirectAttributes.addFlashAttribute("instructorCandidates", instructorCandidates);
            redirectAttributes.addFlashAttribute("studyPrograms", List.of("BIF", "BWI"));
            redirectAttributes.addFlashAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
            redirectAttributes.addFlashAttribute("statuses", List.of("active", "completed", "demo"));

            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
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
        run.setWeeks(weeks);
        run.setExcludedWeeks(excludedWeeks);
        run.setTestDateCount(testDateCount);

        if (instructor != null && !instructor.isEmpty()) {
            try {
                Long instructorId = Long.parseLong(instructor);
                userRepository.findById(instructorId).ifPresent(run::setInstructor);
            } catch (NumberFormatException e) {
                // ignore invalid input
            }
        }

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    // =========================================================================
    // Course run EDIT form (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/{id}/edit")
    public String showEditCourseRunForm(@PathVariable String slug,
                                        @PathVariable Long id,
                                        @AuthenticationPrincipal UserDetails principal,
                                        Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("studyPrograms", List.of("BIF", "BWI"));
        model.addAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
        model.addAttribute("statuses", List.of("active", "completed", "demo"));
        model.addAttribute("isEdit", true);
        model.addAttribute("pageTitle", "Edit course run");

        // Build instructor candidates - ensure current instructor is included
        Set<Long> candidateIds = new LinkedHashSet<>();
        if (run.getInstructor() != null) {
            candidateIds.add(run.getInstructor().getId());
        }
        for (User u : userRepository.findAll()) {
            if (u.isStaff()) candidateIds.add(u.getId());
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            candidateIds.add(cu.getUser().getId());
        }
        List<User> instructorCandidates = new ArrayList<>();
        for (Long uid : candidateIds) {
            userRepository.findById(uid).ifPresent(instructorCandidates::add);
        }
        model.addAttribute("instructorCandidates", instructorCandidates);

        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}")
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String studyProgram,
                                  @RequestParam(required = false) String courseLevel,
                                  @RequestParam(required = false) String instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String startDate,
                                  @RequestParam String endDate,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false, defaultValue = "[]") String excludedWeeks,
                                  @RequestParam(defaultValue = "6") int testDateCount,
                                  @AuthenticationPrincipal UserDetails principal,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format (unless demo)
        String semError = validateSemester(semester, status);
        if (semError != null) {
            redirectAttributes.addFlashAttribute("errorMessage", semError);
            redirectAttributes.addFlashAttribute("title", title);
            redirectAttributes.addFlashAttribute("semester", semester);
            redirectAttributes.addFlashAttribute("studyProgram", studyProgram);
            redirectAttributes.addFlashAttribute("courseLevel", courseLevel);
            redirectAttributes.addFlashAttribute("instructor", instructor);
            redirectAttributes.addFlashAttribute("status", status);
            redirectAttributes.addFlashAttribute("startDate", startDate);
            redirectAttributes.addFlashAttribute("endDate", endDate);
            redirectAttributes.addFlashAttribute("weeks", weeks);
            redirectAttributes.addFlashAttribute("excludedWeeks", excludedWeeks);
            redirectAttributes.addFlashAttribute("testDateCount", testDateCount);

            // Rebuild instructor candidates for the form (passing current id)
            Set<Long> candidateIds = new LinkedHashSet<>();
            for (User u : userRepository.findAll()) {
                if (u.isStaff()) candidateIds.add(u.getId());
            }
            for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
                candidateIds.add(cu.getUser().getId());
            }
            List<User> instructorCandidates = new ArrayList<>();
            for (Long uid : candidateIds) {
                userRepository.findById(uid).ifPresent(instructorCandidates::add);
            }
            redirectAttributes.addFlashAttribute("instructorCandidates", instructorCandidates);
            redirectAttributes.addFlashAttribute("studyPrograms", List.of("BIF", "BWI"));
            redirectAttributes.addFlashAttribute("courseLevels", List.of("PRO-1", "PRO-2"));
            redirectAttributes.addFlashAttribute("statuses", List.of("active", "completed", "demo"));

            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        run.setTitle(title);
        run.setSemester(semester != null && !semester.isBlank() ? semester : null);
        run.setStudyProgram(studyProgram != null && !studyProgram.isBlank() ? studyProgram : null);
        run.setCourseLevel(courseLevel != null && !courseLevel.isBlank() ? courseLevel : null);

        // Handle instructor - empty string should mean no instructor
        if (instructor != null && !instructor.isBlank()) {
            try {
                Long instrId = Long.parseLong(instructor);
                userRepository.findById(instrId).ifPresent(run::setInstructor);
            } catch (NumberFormatException e) {
                run.setInstructor(null);
            }
        } else {
            run.setInstructor(null);
        }

        run.setStatus(status);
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
    // Course run schedule page (spec 002 - moved under run's address)
    // =========================================================================

    @GetMapping("/courseruns/{id}/schedule")
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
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
    // Course run test dates page (spec 002: .../courseruns/<id>/testdates/)
    // =========================================================================

    @GetMapping("/courseruns/{id}/testdates")
    public String courseRunTestDates(@PathVariable String slug,
                                     @PathVariable Long id,
                                     @AuthenticationPrincipal UserDetails principal,
                                     Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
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
    // Test date creation (spec 002)
    // =========================================================================

    @GetMapping("/courseruns/{id}/create-test-dates")
    public String createTestDatesForm(@PathVariable String slug,
                                      @PathVariable Long id,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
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
        var ctx = buildContext(user, course);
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
                created.add(td);
                generated++;
            }
            current = current.plusWeeks(intervalWeeks);
        }

        redirectAttributes.addFlashAttribute("successMessage", "Created " + generated + " test dates.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/testdates";
    }

    // =========================================================================
    // Export test date registrations (spec 002 - relocated)
    // =========================================================================

    @GetMapping("/courseruns/{courseRunId}/testdates/registrations/{id}/export")
    public void exportTestDate(@PathVariable String slug,
                               @PathVariable Long id,
                               @AuthenticationPrincipal UserDetails principal,
                               jakarta.servlet.http.HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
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
    // Record test results (spec 002 - relocated)
    // =========================================================================

    @GetMapping("/courseruns/{courseRunId}/testdates/registrations/{id}/results")
    public String testResultsForm(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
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

    @PostMapping("/courseruns/{courseRunId}/testdates/registrations/{id}/results")
    public String recordTestResults(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        var ctx = buildContext(user, course);
        requireInstructor(ctx);

        TestDate testDate = testDateRepository.findWithCourseRunById(id)
                .filter(td -> td.getCourseRun().getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        Long courseRunId = testDate.getCourseRun().getId();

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
                        return "redirect:/courses/" + slug + "/instructor/courseruns/" + courseRunId + "/testdates/registrations/" + id + "/results";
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
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + courseRunId + "/testdates/registrations/" + id + "/results";
    }
}
