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
    private void requireInstructor(CourseContext ctx) {
        if (!ctx.canInstruct()) {
        if (!ctx.canInstruct()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Instructor access required");
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Instructor access required");
        }
        }
    }
    }


    private void requireAccess(CourseContext ctx) {
    private void requireAccess(CourseContext ctx) {
        if (!ctx.canAccess()) {
        if (!ctx.canAccess()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Course access required");
        }
        }
    }
    }


    /** Message shown when a non-instructor tries to view or use the enrollment controls. */
    /** Message shown when a non-instructor tries to view or use the enrollment controls. */
    private static final String ENROLLMENT_DENIED = "Only instructors can change enrollments.";
    private static final String ENROLLMENT_DENIED = "Only instructors can change enrollments.";


    // =========================================================================
    // =========================================================================
    // Dashboard
    // Dashboard
    // =========================================================================
    // =========================================================================


    @GetMapping("")
    @GetMapping("")
    public String dashboard(@PathVariable String slug,
    public String dashboard(@PathVariable String slug,
                            @AuthenticationPrincipal UserDetails principal,
                            @AuthenticationPrincipal UserDetails principal,
                            Model model) {
                            Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        long participantCount = courseUserRepository.findByCourseAndIsParticipantTrue(course).size();
        long participantCount = courseUserRepository.findByCourseAndIsParticipantTrue(course).size();
        long pendingRequests = accessRequestRepository.findByCourseOrderByRequestedAt(course).size();
        long pendingRequests = accessRequestRepository.findByCourseOrderByRequestedAt(course).size();
        List<CourseRun> runs = courseRunRepository.findByCourseOrderByStartDate(course);
        List<CourseRun> runs = courseRunRepository.findByCourseOrderByStartDate(course);


        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("participantCount", participantCount);
        model.addAttribute("participantCount", participantCount);
        model.addAttribute("pendingRequests", pendingRequests);
        model.addAttribute("pendingRequests", pendingRequests);
        model.addAttribute("runs", runs);
        model.addAttribute("runs", runs);
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/instructor_dashboard";
        return "courses/instructor_dashboard";
    }
    }


    // =========================================================================
    // =========================================================================
    // Participant overview
    // Participant overview
    // =========================================================================
    // =========================================================================


    @GetMapping("/overview")
    @GetMapping("/overview")
    public String participantOverview(@PathVariable String slug,
    public String participantOverview(@PathVariable String slug,
                                      @RequestParam(required = false) String format,
                                      @RequestParam(required = false) String format,
                                      @AuthenticationPrincipal UserDetails principal,
                                      @AuthenticationPrincipal UserDetails principal,
                                      Model model,
                                      Model model,
                                      HttpServletResponse response) throws Exception {
                                      HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);


        if ("csv".equals(format)) {
        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Tests Failed");
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Tests Failed");
            for (ProgressService.ParticipantOverviewRow row : rows) {
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d%n",
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed());
                        row.testsRegistered(), row.testsPassed(), row.testsFailed());
            }
            }
            return null;
            return null;
        }
        }


        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("rows", rows);
        model.addAttribute("rows", rows);
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/participant_overview";
        return "courses/participant_overview";
    }
    }


    // =========================================================================
    // =========================================================================
    // Access requests
    // Access requests
    // =========================================================================
    // =========================================================================


    @GetMapping("/requests")
    @GetMapping("/requests")
    public String listRequests(@PathVariable String slug,
    public String listRequests(@PathVariable String slug,
                               @AuthenticationPrincipal UserDetails principal,
                               @AuthenticationPrincipal UserDetails principal,
                               Model model) {
                               Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        List<CourseAccessRequest> requests = accessRequestRepository.findByCourseOrderByRequestedAt(course);
        List<CourseAccessRequest> requests = accessRequestRepository.findByCourseOrderByRequestedAt(course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("requests", requests);
        model.addAttribute("requests", requests);
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/manage_access_requests";
        return "courses/manage_access_requests";
    }
    }


    @PostMapping("/requests/{id}/approve")
    @PostMapping("/requests/{id}/approve")
    public String approveRequest(@PathVariable String slug,
    public String approveRequest(@PathVariable String slug,
                                 @PathVariable Long id,
                                 @PathVariable Long id,
                                 @RequestParam(defaultValue = "normal") String pace,
                                 @RequestParam(defaultValue = "normal") String pace,
                                 @AuthenticationPrincipal UserDetails principal,
                                 @AuthenticationPrincipal UserDetails principal,
                                 RedirectAttributes redirectAttributes) {
                                 RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));


        // Create or update CourseUser
        // Create or update CourseUser
        CourseUser cu = courseUserRepository.findByUserAndCourse(req.getUser(), course)
        CourseUser cu = courseUserRepository.findByUserAndCourse(req.getUser(), course)
                .orElse(new CourseUser());
                .orElse(new CourseUser());
        cu.setUser(req.getUser());
        cu.setUser(req.getUser());
        cu.setCourse(course);
        cu.setCourse(course);
        cu.setParticipant(true);
        cu.setParticipant(true);
        cu.setPace(pace);
        cu.setPace(pace);
        courseUserRepository.save(cu);
        courseUserRepository.save(cu);


        accessRequestRepository.delete(req);
        accessRequestRepository.delete(req);
        redirectAttributes.addFlashAttribute("successMessage",
        redirectAttributes.addFlashAttribute("successMessage",
                "Approved: " + req.getUser().getDisplayName());
                "Approved: " + req.getUser().getDisplayName());
        return "redirect:/courses/" + slug + "/instructor/requests";
        return "redirect:/courses/" + slug + "/instructor/requests";
    }
    }


    @PostMapping("/requests/{id}/reject")
    @PostMapping("/requests/{id}/reject")
    public String rejectRequest(@PathVariable String slug,
    public String rejectRequest(@PathVariable String slug,
                                @PathVariable Long id,
                                @PathVariable Long id,
                                @AuthenticationPrincipal UserDetails principal,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
        CourseAccessRequest req = accessRequestRepository.findWithUserAndCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));


        accessRequestRepository.delete(req);
        accessRequestRepository.delete(req);
        redirectAttributes.addFlashAttribute("successMessage", "Request rejected.");
        redirectAttributes.addFlashAttribute("successMessage", "Request rejected.");
        return "redirect:/courses/" + slug + "/instructor/requests";
        return "redirect:/courses/" + slug + "/instructor/requests";
    }
    }


    // =========================================================================
    // =========================================================================
    // Participants management
    // Participants management
    // =========================================================================
    // =========================================================================


    @GetMapping("/participants")
    @GetMapping("/participants")
    public String listParticipants(@PathVariable String slug,
    public String listParticipants(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
                                   Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        List<CourseUser> participants = courseUserRepository.findParticipantsByCourse(course);
        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("participants", participants);
        model.addAttribute("participants", participants);
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/manage_participants";
        return "courses/manage_participants";
    }
    }


    @PostMapping("/participants/{id}/remove")
    @PostMapping("/participants/{id}/remove")
    public String removeParticipant(@PathVariable String slug,
    public String removeParticipant(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseUser cu = courseUserRepository.findById(id)
        CourseUser cu = courseUserRepository.findById(id)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));


        if (cu.isInstructor()) {
        if (cu.isInstructor()) {
            cu.setParticipant(false);
            cu.setParticipant(false);
            courseUserRepository.save(cu);
            courseUserRepository.save(cu);
        } else {
        } else {
            courseUserRepository.delete(cu);
            courseUserRepository.delete(cu);
        }
        }
        redirectAttributes.addFlashAttribute("successMessage", "Participant removed.");
        redirectAttributes.addFlashAttribute("successMessage", "Participant removed.");
        return "redirect:/courses/" + slug + "/instructor/participants";
        return "redirect:/courses/" + slug + "/instructor/participants";
    }
    }


    @PostMapping("/participants/{id}/change-pace")
    @PostMapping("/participants/{id}/change-pace")
    public String changeParticipantPace(@PathVariable String slug,
    public String changeParticipantPace(@PathVariable String slug,
                                        @PathVariable Long id,
                                        @PathVariable Long id,
                                        @RequestParam String pace,
                                        @RequestParam String pace,
                                        @AuthenticationPrincipal UserDetails principal,
                                        @AuthenticationPrincipal UserDetails principal,
                                        RedirectAttributes redirectAttributes) {
                                        RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseUser cu = courseUserRepository.findById(id)
        CourseUser cu = courseUserRepository.findById(id)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));


        cu.setPace(pace);
        cu.setPace(pace);
        courseUserRepository.save(cu);
        courseUserRepository.save(cu);
        redirectAttributes.addFlashAttribute("successMessage", "Pace updated.");
        redirectAttributes.addFlashAttribute("successMessage", "Pace updated.");
        return "redirect:/courses/" + slug + "/instructor/participants";
        return "redirect:/courses/" + slug + "/instructor/participants";
    }
    }


    // =========================================================================
    // =========================================================================
    // Course runs
    // Course runs
    // =========================================================================
    // =========================================================================


    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final Pattern SEMESTER_PATTERN = Pattern.compile("^\\d{4}-(SS|WS)$");
    private static final String SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS.";
    private static final String SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS.";


    @GetMapping("/courseruns")
    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(name = "status", defaultValue = "all") String statusFilter,
                                 @RequestParam(name = "status", defaultValue = "all") String statusFilter,
                                 @RequestParam(name = "scope", defaultValue = "all") String scope,
                                 @RequestParam(name = "scope", defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
                                 Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));
        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));


        if (!"all".equalsIgnoreCase(statusFilter)) {
        if (!"all".equalsIgnoreCase(statusFilter)) {
            runs.removeIf(r -> !statusFilter.equalsIgnoreCase(r.getStatus()));
            runs.removeIf(r -> !statusFilter.equalsIgnoreCase(r.getStatus()));
        }
        }
        if ("my".equalsIgnoreCase(scope)) {
        if ("my".equalsIgnoreCase(scope)) {
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
        }
        }


        // Sort: semester descending (newest first, unset last), then study
        // Sort: semester descending (newest first, unset last), then study
        // program ascending, then course level ascending.
        // program ascending, then course level ascending.
        runs.sort(Comparator
        runs.sort(Comparator
                .comparing(CourseRun::getSemester, Comparator.nullsLast(Comparator.reverseOrder()))
                .comparing(CourseRun::getSemester, Comparator.nullsLast(Comparator.reverseOrder()))
                .thenComparing(CourseRun::getStudyProgram, Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(CourseRun::getStudyProgram, Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(CourseRun::getCourseLevel, Comparator.nullsLast(Comparator.naturalOrder())));
                .thenComparing(CourseRun::getCourseLevel, Comparator.nullsLast(Comparator.naturalOrder())));


        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        Map<Long, String> instructorNames = new HashMap<>();
        Map<Long, String> instructorNames = new HashMap<>();
        for (CourseRun run : runs) {
        for (CourseRun run : runs) {
            // Enrolled count excludes staff-role users and Demo-run enrollments (Requirement 6).
            // Enrolled count excludes staff-role users and Demo-run enrollments (Requirement 6).
            long enrolled = "demo".equalsIgnoreCase(run.getStatus())
            long enrolled = "demo".equalsIgnoreCase(run.getStatus())
                    ? 0L
                    ? 0L
                    : courseRunEnrollmentRepository.countNonStaffByCourseRun(run);
                    : courseRunEnrollmentRepository.countNonStaffByCourseRun(run);
            enrollmentCounts.put(run.getId(), enrolled);
            enrollmentCounts.put(run.getId(), enrolled);
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            if (run.getInstructor() != null) {
            if (run.getInstructor() != null) {
                instructorNames.put(run.getId(), run.getInstructor().getUsername());
                instructorNames.put(run.getId(), run.getInstructor().getUsername());
            }
            }
        }
        }


        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("instructorNames", instructorNames);
        model.addAttribute("instructorNames", instructorNames);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        model.addAttribute("scope", scope);
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
        return "courses/manage_course_runs";
    }
    }


    // =========================================================================
    // =========================================================================
    // Course run create / edit
    // Course run create / edit
    // =========================================================================
    // =========================================================================


    private List<User> instructorCandidates(Course course, User assigned) {
    private List<User> instructorCandidates(Course course, User assigned) {
        Map<Long, User> byId = new LinkedHashMap<>();
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.put(u.getId(), u);
            byId.put(u.getId(), u);
        }
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        }
        if (assigned != null) {
        if (assigned != null) {
            byId.putIfAbsent(assigned.getId(), assigned);
            byId.putIfAbsent(assigned.getId(), assigned);
        }
        }
        List<User> list = new ArrayList<>(byId.values());
        List<User> list = new ArrayList<>(byId.values());
        list.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        list.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        return list;
        return list;
    }
    }


    private Map<String, String> formData(CourseRun run) {
    private Map<String, String> formData(CourseRun run) {
        Map<String, String> form = new LinkedHashMap<>();
        Map<String, String> form = new LinkedHashMap<>();
        form.put("title", run.getTitle());
        form.put("title", run.getTitle());
        form.put("semester", run.getSemester());
        form.put("semester", run.getSemester());
        form.put("studyProgram", run.getStudyProgram());
        form.put("studyProgram", run.getStudyProgram());
        form.put("courseLevel", run.getCourseLevel());
        form.put("courseLevel", run.getCourseLevel());
        form.put("instructorId", run.getInstructor() == null ? null : run.getInstructor().getId().toString());
        form.put("instructorId", run.getInstructor() == null ? null : run.getInstructor().getId().toString());
        form.put("status", run.getStatus() == null ? "active" : run.getStatus());
        form.put("status", run.getStatus() == null ? "active" : run.getStatus());
        form.put("startDate", run.getStartDate() == null ? null : run.getStartDate().toString());
        form.put("startDate", run.getStartDate() == null ? null : run.getStartDate().toString());
        form.put("endDate", run.getEndDate() == null ? null : run.getEndDate().toString());
        form.put("endDate", run.getEndDate() == null ? null : run.getEndDate().toString());
        form.put("weeks", String.valueOf(run.getWeeks()));
        form.put("weeks", String.valueOf(run.getWeeks()));
        form.put("excludedWeeks", run.getExcludedWeeks());
        form.put("excludedWeeks", run.getExcludedWeeks());
        form.put("testDateCount", String.valueOf(run.getTestDateCount()));
        form.put("testDateCount", String.valueOf(run.getTestDateCount()));
        return form;
        return form;
    }
    }


    /** Rebuilds the form view map from raw submitted params, to redisplay after a rejection. */
    /** Rebuilds the form view map from raw submitted params, to redisplay after a rejection. */
    private Map<String, String> formFromParams(Map<String, String> params) {
    private Map<String, String> formFromParams(Map<String, String> params) {
        Map<String, String> form = new LinkedHashMap<>();
        Map<String, String> form = new LinkedHashMap<>();
        form.put("title", params.get("title"));
        form.put("title", params.get("title"));
        form.put("semester", params.get("semester"));
        form.put("semester", params.get("semester"));
        form.put("studyProgram", params.get("study_program"));
        form.put("studyProgram", params.get("study_program"));
        form.put("courseLevel", params.get("course_level"));
        form.put("courseLevel", params.get("course_level"));
        form.put("instructorId", params.get("instructor"));
        form.put("instructorId", params.get("instructor"));
        form.put("status", params.getOrDefault("status", "active"));
        form.put("status", params.getOrDefault("status", "active"));
        form.put("startDate", params.get("start_date"));
        form.put("startDate", params.get("start_date"));
        form.put("endDate", params.get("end_date"));
        form.put("endDate", params.get("end_date"));
        form.put("weeks", params.getOrDefault("weeks", "12"));
        form.put("weeks", params.getOrDefault("weeks", "12"));
        form.put("excludedWeeks", params.get("excluded_weeks"));
        form.put("excludedWeeks", params.get("excluded_weeks"));
        form.put("testDateCount", params.getOrDefault("test_date_count", "6"));
        form.put("testDateCount", params.getOrDefault("test_date_count", "6"));
        return form;
        return form;
    }
    }


    @GetMapping("/courseruns/new")
    @GetMapping("/courseruns/new")
    public String newCourseRunForm(@PathVariable String slug,
    public String newCourseRunForm(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
                                   Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseRun run = new CourseRun();
        CourseRun run = new CourseRun();
        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("form", formData(run));
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, null));
        model.addAttribute("candidates", instructorCandidates(course, null));
        model.addAttribute("heading", "Create course run");
        model.addAttribute("heading", "Create course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
        return "courses/course_run_form";
    }
    }


    @PostMapping("/courseruns/new")
    @PostMapping("/courseruns/new")
    @Transactional
    @Transactional
    public String createCourseRun(@PathVariable String slug,
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam Map<String, String> params,
                                  @RequestParam Map<String, String> params,
                                  @AuthenticationPrincipal UserDetails principal,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseRun run = new CourseRun();
        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setCourse(course);
        String error = applyForm(run, params, course);
        String error = applyForm(run, params, course);
        if (error != null) {
        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, null));
            model.addAttribute("candidates", instructorCandidates(course, null));
            model.addAttribute("heading", "Create course run");
            model.addAttribute("heading", "Create course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
            model.addAttribute("errorMessage", error);
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
            return "courses/course_run_form";
        }
        }
        courseRunRepository.save(run);
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        redirectAttributes.addFlashAttribute("successMessage", "Course run created.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }
    }


    @GetMapping("/courseruns/{id}/edit")
    @GetMapping("/courseruns/{id}/edit")
    public String editCourseRunForm(@PathVariable String slug,
    public String editCourseRunForm(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
                                    Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseRun run = courseRunRepository.findWithCourseById(id)
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));


        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("form", formData(run));
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
        model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
        model.addAttribute("heading", "Edit course run");
        model.addAttribute("heading", "Edit course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
        return "courses/course_run_form";
    }
    }


    @PostMapping("/courseruns/{id}/edit")
    @PostMapping("/courseruns/{id}/edit")
    @Transactional
    @Transactional
    public String updateCourseRun(@PathVariable String slug,
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @PathVariable Long id,
                                  @RequestParam Map<String, String> params,
                                  @RequestParam Map<String, String> params,
                                  @AuthenticationPrincipal UserDetails principal,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseRun run = courseRunRepository.findWithCourseById(id)
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));


        String error = applyForm(run, params, course);
        String error = applyForm(run, params, course);
        if (error != null) {
        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
            model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
            model.addAttribute("heading", "Edit course run");
            model.addAttribute("heading", "Edit course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
            model.addAttribute("errorMessage", error);
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
            return "courses/course_run_form";
        }
        }
        courseRunRepository.save(run);
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }
    }


    /**
    /**
     * Applies submitted form values to the run. Returns an error message if the
     * Applies submitted form values to the run. Returns an error message if the
     * submission is rejected (and leaves the run unsaved), or null on success.
     * submission is rejected (and leaves the run unsaved), or null on success.
     */
     */
    private String applyForm(CourseRun run, Map<String, String> params, Course course) {
    private String applyForm(CourseRun run, Map<String, String> params, Course course) {
        String status = trimToNull(params.get("status"));
        String status = trimToNull(params.get("status"));
        if (status == null) status = "active";
        if (status == null) status = "active";
        status = status.toLowerCase();
        status = status.toLowerCase();


        // The semester format rule rejects a malformed value. An unset semester is
        // The semester format rule rejects a malformed value. An unset semester is
        // left as-is (it stays an unfilled identity attribute, not a format error);
        // left as-is (it stays an unfilled identity attribute, not a format error);
        // a Demo run is exempt from the rule entirely (Requirement 7).
        // a Demo run is exempt from the rule entirely (Requirement 7).
        String semester = trimToNull(params.get("semester"));
        String semester = trimToNull(params.get("semester"));
        if (!"demo".equals(status) && semester != null && !SEMESTER_PATTERN.matcher(semester).matches()) {
        if (!"demo".equals(status) && semester != null && !SEMESTER_PATTERN.matcher(semester).matches()) {
            return SEMESTER_ERROR;
            return SEMESTER_ERROR;
        }
        }


        run.setTitle(orEmpty(params.get("title")));
        run.setTitle(orEmpty(params.get("title")));
        run.setSemester(semester);
        run.setSemester(semester);
        run.setStudyProgram(trimToNull(params.get("study_program")));
        run.setStudyProgram(trimToNull(params.get("study_program")));
        run.setCourseLevel(trimToNull(params.get("course_level")));
        run.setCourseLevel(trimToNull(params.get("course_level")));
        run.setStatus(status);
        run.setStatus(status);


        String instructorId = trimToNull(params.get("instructor"));
        String instructorId = trimToNull(params.get("instructor"));
        if (instructorId == null) {
        if (instructorId == null) {
            run.setInstructor(null);
            run.setInstructor(null);
        } else {
        } else {
            userRepository.findById(Long.parseLong(instructorId)).ifPresent(run::setInstructor);
            userRepository.findById(Long.parseLong(instructorId)).ifPresent(run::setInstructor);
        }
        }


        String startDate = trimToNull(params.get("start_date"));
        String startDate = trimToNull(params.get("start_date"));
        if (startDate != null) run.setStartDate(LocalDate.parse(startDate));
        if (startDate != null) run.setStartDate(LocalDate.parse(startDate));
        String endDate = trimToNull(params.get("end_date"));
        String endDate = trimToNull(params.get("end_date"));
        if (endDate != null) run.setEndDate(LocalDate.parse(endDate));
        if (endDate != null) run.setEndDate(LocalDate.parse(endDate));


        String weeks = trimToNull(params.get("weeks"));
        String weeks = trimToNull(params.get("weeks"));
        if (weeks != null) run.setWeeks(Integer.parseInt(weeks));
        if (weeks != null) run.setWeeks(Integer.parseInt(weeks));


        String excluded = trimToNull(params.get("excluded_weeks"));
        String excluded = trimToNull(params.get("excluded_weeks"));
        run.setExcludedWeeks(normalizeExcludedWeeks(excluded));
        run.setExcludedWeeks(normalizeExcludedWeeks(excluded));


        String testDateCount = trimToNull(params.get("test_date_count"));
        String testDateCount = trimToNull(params.get("test_date_count"));
        if (testDateCount != null) run.setTestDateCount(Integer.parseInt(testDateCount));
        if (testDateCount != null) run.setTestDateCount(Integer.parseInt(testDateCount));


        // Start/end dates are not identity attributes and a run may be created
        // Start/end dates are not identity attributes and a run may be created
        // without them; the columns are non-null, so fall back to sensible values
        // without them; the columns are non-null, so fall back to sensible values
        // rather than reject the run.
        // rather than reject the run.
        if (run.getStartDate() == null) run.setStartDate(LocalDate.now());
        if (run.getStartDate() == null) run.setStartDate(LocalDate.now());
        if (run.getEndDate() == null) run.setEndDate(run.getStartDate().plusWeeks(Math.max(run.getWeeks(), 1)));
        if (run.getEndDate() == null) run.setEndDate(run.getStartDate().plusWeeks(Math.max(run.getWeeks(), 1)));


        return null;
        return null;
    }
    }


    private static String trimToNull(String s) {
    private static String trimToNull(String s) {
        if (s == null) return null;
        if (s == null) return null;
        String t = s.trim();
        String t = s.trim();
        return t.isEmpty() ? null : t;
        return t.isEmpty() ? null : t;
    }
    }


    private static String orEmpty(String s) {
    private static String orEmpty(String s) {
        return s == null ? "" : s.trim();
        return s == null ? "" : s.trim();
    }
    }


    private static String normalizeExcludedWeeks(String raw) {
    private static String normalizeExcludedWeeks(String raw) {
        if (raw == null) return "[]";
        if (raw == null) return "[]";
        List<String> nums = new ArrayList<>();
        List<String> nums = new ArrayList<>();
        for (String part : raw.split("[,\\s\\[\\]]+")) {
        for (String part : raw.split("[,\\s\\[\\]]+")) {
            String p = part.trim();
            String p = part.trim();
            if (p.isEmpty()) continue;
            if (p.isEmpty()) continue;
            try {
            try {
                nums.add(String.valueOf(Integer.parseInt(p)));
                nums.add(String.valueOf(Integer.parseInt(p)));
            } catch (NumberFormatException ignored) {}
            } catch (NumberFormatException ignored) {}
        }
        }
        return "[" + String.join(", ", nums) + "]";
        return "[" + String.join(", ", nums) + "]";
    }
    }


    @GetMapping("/courseruns/{id}/schedule")
    @GetMapping("/courseruns/{id}/schedule")
    public String courseRunSchedule(@PathVariable String slug,
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
                                    Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseRun run = courseRunRepository.findWithCourseById(id)
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));


        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);


        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("run", run);
        model.addAttribute("units", units);
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("testDates", testDates);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
        return "courses/course_run_schedule";
    }
    }


    // =========================================================================
    // =========================================================================
    // Course-run overview (participants scoped to one run)
    // Course-run overview (participants scoped to one run)
    // =========================================================================
    // =========================================================================


    private CourseRun resolveRun(Long id, Course course) {
    private CourseRun resolveRun(Long id, Course course) {
        return courseRunRepository.findWithCourseById(id)
        return courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }
    }


    /** The course-users backing this run's enrolled participants, with their real user loaded. */
    /** The course-users backing this run's enrolled participants, with their real user loaded. */
    private List<CourseUser> runParticipants(CourseRun run, Course course) {
    private List<CourseUser> runParticipants(CourseRun run, Course course) {
        List<CourseUser> participants = new ArrayList<>();
        List<CourseUser> participants = new ArrayList<>();
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByCourseRunWithUser(run)) {
        for (CourseRunEnrollment e : courseRunEnrollmentRepository.findByCourseRunWithUser(run)) {
            User u = e.getUser();
            User u = e.getUser();
            CourseUser existing = courseUserRepository.findByUserAndCourse(u, course).orElse(null);
            CourseUser existing = courseUserRepository.findByUserAndCourse(u, course).orElse(null);
            CourseUser cu = new CourseUser();
            CourseUser cu = new CourseUser();
            cu.setUser(u);
            cu.setUser(u);
            cu.setCourse(course);
            cu.setCourse(course);
            cu.setPace(existing != null ? existing.getPace() : "normal");
            cu.setPace(existing != null ? existing.getPace() : "normal");
            participants.add(cu);
            participants.add(cu);
        }
        }
        return participants;
        return participants;
    }
    }


    @GetMapping("/courseruns/{id}/overview")
    @GetMapping("/courseruns/{id}/overview")
    public String courseRunOverview(@PathVariable String slug,
    public String courseRunOverview(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @PathVariable Long id,
                                    @RequestParam(required = false) String format,
                                    @RequestParam(required = false) String format,
                                    @AuthenticationPrincipal UserDetails principal,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model,
                                    Model model,
                                    HttpServletResponse response) throws Exception {
                                    HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);
        requireInstructor(ctx);


        CourseRun run = resolveRun(id, course);
        CourseRun run = resolveRun(id, course);
        List<CourseUser> participants = runParticipants(run, course);
        List<CourseUser> participants = runParticipants(run, course);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);
        List<ProgressService.ParticipantOverviewRow> rows = progressService.getInstructorOverview(course, participants);


        if ("csv".equals(format)) {
        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Tests Failed,Next Unit,Next Test");
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Tests Failed,Next Unit,Next Test");
            for (ProgressService.ParticipantOverviewRow row : rows) {
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%s,%s%n",
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%s,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed(),
                        row.nextUnit(), row.nextTest());
                        row.nextUnit(), row.nextTest());
            }
            }
            return null;
            return null;
        }
        }


        model.addAttribute("ctx", ctx);
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("rows", rows);
        model.addAttribute("currentUser", user);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
        return "courses/course_run_overview";
    }
    }


    // =========================================================================
    // =========================================================================
    // Course-run enrollments (enroll / remove participants of one run)
    // Course-run enrollments (enroll / remove participants of one run)
    // =========================================================================
    // =========================================================================


    @GetMapping("/courseruns/{id}/enrollments")
    @GetMapping("/courseruns/{id}/enrollments")
    public String courseRunEnrollments(@PathVariable String slug,
    public String courseRunEnrollments(@PathVariable String slug,
                                       @PathVariable Long id,
                                       @PathVariable Long id,
                                       @AuthenticationPrincipal UserDetails principal,
                                       @AuthenticationPrincipal UserDetails principal,
                                       Model model) {
                                       Model model) {
        User user = resolveUser(principal);
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        CourseContext ctx = buildContext(user, course);
        requireAccess(ctx);
        requireAccess(ctx);


        CourseRun run = resolveRun(id, course);
        CourseRun run = resolveRun(id, course);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);
        Set<Long> enrolledUserIds = new HashSet<>();
        Set<Long> enrolledUserIds = new HashSet<>();
        for (CourseRunEnrollment e : enrollments) enrolledUserIds.add(e.getUser().getId());
        for (CourseRunEnrollment e : enrollments) enrolledUserIds.add(e.getUser().getId());


        List<CourseUser> available = new ArrayList<>();
        List<CourseUser> available = new ArrayList<>();
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
        for (CourseUser cu : courseUserRepository.findParticipantsByCourse(course)) {
            if (!enrolledUserIds.contains(cu.getUser().getId())) available.add(cu);
            if (!enrolledUserIds.contains(cu.getUser().getId())) available.add(cu);
        }
        }


        // Move destinations per enrollment: the course's other runs this participant is
        // Move destinations per enrollment: the course's other runs this participant is
        // not already enrolled in (Requirement 4) — never the current run, never one they hold.
        // not already enrolled in (Requirement 4) — never the current run, never one they hold.
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);
        Map<Long, List<CourseRun>> moveCandidates = new HashMap<>();
        for (CourseRunEnrollment e : enrollments) {
            Set<Long> heldRunIds = new HashSet<>();
            for (CourseRunEnrollment ue : courseRunEnrollmentRepository.findByUserAndCourseId(e.getUser(), course.getId())) {
                heldRunIds.add(ue.getCourseRun().getId());
            }
            List<CourseRun> candidates = new ArrayList<>();
            for (CourseRun r : allRuns) {
                if (!heldRunIds.contains(r.getId())) candidates.add(r);
            }
            moveCandidates.put(e.getId(), candidates);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("available", available);
        model.addAttribute("moveCandidates", moveCandidates);
        model.addAttribute("currentUser", user);

        boolean canManage = ctx.canInstruct();
        model.addAttribute("canManage", canManage);
        if (!canManage) {
            model.addAttribute("errorMessage", ENROLLMENT_DENIED);
        }
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/enroll")
    @Transactional
    public String enrollInRun(@PathVariable String slug,
                              @PathVariable Long id,
                              @RequestParam("course_user_id") Long courseUserId,
                              @AuthenticationPrincipal UserDetails principal,
                              RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_DENIED);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = resolveRun(id, course);
        CourseUser cu = courseUserRepository.findById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        User target = cu.getUser();

        if (courseRunEnrollmentRepository.findByUserAndCourseRun(target, run).isEmpty()) {
            long count = courseRunEnrollmentRepository.countByCourseRun(run);
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(target);
            enrollment.setCourseRun(run);
            enrollment.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(enrollment);
        }
        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + target.getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/remove")
    @Transactional
    public String removeFromRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @PathVariable Long enrollmentId,
                                @AuthenticationPrincipal UserDetails principal,
                                RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_DENIED);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = resolveRun(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        String username = enrollment.getUser().getUsername();
        courseRunEnrollmentRepository.delete(enrollment);
        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/move")
    @Transactional
    public String moveToRun(@PathVariable String slug,
                            @PathVariable Long id,
                            @PathVariable Long enrollmentId,
                            @RequestParam("target_run_id") Long targetRunId,
                            @AuthenticationPrincipal UserDetails principal,
                            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage", ENROLLMENT_DENIED);
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = resolveRun(id, course);
        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        CourseRun target = resolveRun(targetRunId, course);
        User participant = enrollment.getUser();

        // Never move to the run they are being moved from, nor to one they already hold
        // (Requirement 4). Recorded results are untouched — they survive the move (Requirement 3).
        if (!target.getId().equals(run.getId())
                && courseRunEnrollmentRepository.findByUserAndCourseRun(participant, target).isEmpty()) {
            long count = courseRunEnrollmentRepository.countByCourseRun(target);
            CourseRunEnrollment moved = new CourseRunEnrollment();
            moved.setUser(participant);
            moved.setCourseRun(target);
            moved.setSequence((int) count + 1);
            courseRunEnrollmentRepository.save(moved);
            courseRunEnrollmentRepository.delete(enrollment);
        }
        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + participant.getUsername() + " to " + target.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    // =========================================================================
    // Test dates page (per run)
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

    @PostMapping("/courseruns/{id}/create-test-dates")
    @Transactional
    public String createTestDates(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam("first_date") String firstDate,
                                  @RequestParam("first_time") String firstTime,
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
            Double percentage = testResultRepository.findByTestRegistration(reg)
                    .map(TestResult::getPercentage).orElse(null);
            writer.printf("%s,%s,%s,%s,%s%n",
                    reg.getUser().getDisplayName(),
                    reg.getUser().getEmail(),
                    reg.getTest().getTitle(),
                    reg.getRegisteredAt().format(fmt),
                    percentage == null ? "" : percentage.toString());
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
        List<String> rejected = new ArrayList<>();
        for (TestRegistration reg : registrations) {
            String prefix = "reg_" + reg.getId() + "_";
            String attendedStr = params.get(prefix + "attended");
            String percentageStr = params.get(prefix + "percentage");
            boolean hasScore = percentageStr != null && !percentageStr.isBlank();
            if (attendedStr == null && !hasScore) continue;

            Double percentage = null;
            if (hasScore) {
                try {
                    percentage = Double.parseDouble(percentageStr.trim().replace(',', '.'));
                } catch (NumberFormatException ignored) {}
                if (percentage == null || percentage < 0 || percentage > 100) {
                    rejected.add(reg.getUser().getDisplayName() + " (\"" + percentageStr.trim() + "\")");
                    continue;
                }
            }

            TestResult result = testResultRepository.findByTestRegistration(reg)
                    .orElse(new TestResult());
            result.setTestRegistration(reg);
            result.setAttended("on".equals(attendedStr) || "true".equals(attendedStr));
            result.setRecordedAt(LocalDateTime.now());
            result.setRecordedBy(user);

            if (percentage != null) {
                result.setPercentage(percentage);
            }

            String passedStr = params.get(prefix + "passed");
            if (passedStr != null && !passedStr.isBlank()) {
                result.setPassed("true".equals(passedStr) || "on".equals(passedStr));
            }

            String notes = params.get(prefix + "notes");
            result.setNotes(notes);

            testResultRepository.save(result);
        }

        if (!rejected.isEmpty()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Score must be a percentage between 0 and 100 — not saved for: "
                            + String.join(", ", rejected) + ".");
        } else {
            redirectAttributes.addFlashAttribute("successMessage", "Results saved.");
        }
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
