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
    private final TestRepository testRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final UnitProgressRepository unitProgressRepository;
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
                                UnitProgressRepository unitProgressRepository,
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
        this.unitProgressRepository = unitProgressRepository;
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

    /** Populates model with the list of active runs this user instructs. */
    @org.springframework.web.bind.annotation.ModelAttribute("activeInstructorRuns")
    public java.util.List<CourseRun> populateActiveInstructorRuns(
            @PathVariable String slug,
            @AuthenticationPrincipal UserDetails principal) {
        try {
            User user = resolveUser(principal);
            Course course = resolveCourse(slug);
            // Only include runs that belong to this course.
            List<CourseRun> runs = courseRunRepository.findByInstructorAndStatusActive(user);
            return runs.stream()
                    .filter(r -> r.getCourse().getId().equals(course.getId()))
                    .toList();
        } catch (Exception e) {
            return java.util.Collections.emptyList();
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
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Failed");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed());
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
    private static final String SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS.";

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(name = "status", defaultValue = "all") String statusFilter,
                                 @RequestParam(name = "scope", defaultValue = "all") String scope,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        List<CourseRun> runs = new ArrayList<>(courseRunRepository.findByCourseWithInstructor(course));

        if (!"all".equalsIgnoreCase(statusFilter)) {
            runs.removeIf(r -> !statusFilter.equalsIgnoreCase(r.getStatus()));
        }
        if ("my".equalsIgnoreCase(scope)) {
            runs.removeIf(r -> r.getInstructor() == null || !r.getInstructor().getId().equals(user.getId()));
        }

        // Sort: semester descending (newest first, unset last), then study
        // program ascending, then course level ascending.
        runs.sort(Comparator
                .comparing(CourseRun::getSemester, Comparator.nullsLast(Comparator.reverseOrder()))
                .thenComparing(CourseRun::getStudyProgram, Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(CourseRun::getCourseLevel, Comparator.nullsLast(Comparator.naturalOrder())));

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        Map<Long, String> instructorNames = new HashMap<>();
        for (CourseRun run : runs) {
            // Use non-staff, non-demo count for the Enrolled figure shown on the course-run list.
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countNonStaffNonDemoByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
            if (run.getInstructor() != null) {
                instructorNames.put(run.getId(), run.getInstructor().getUsername());
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("instructorNames", instructorNames);
        model.addAttribute("statusFilter", statusFilter);
        model.addAttribute("scope", scope);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    // =========================================================================
    // Course run overview (per-run participant list)
    // =========================================================================

    @GetMapping("/courseruns/{id}/overview")
    public String courseRunOverview(
            @PathVariable String slug,
            @PathVariable Long id,
            @RequestParam(required = false) String format,
            @AuthenticationPrincipal UserDetails principal,
            Model model,
            HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        ProgressService.RunOverviewResult overviewResult =
                progressService.getRunParticipantOverview(course, run);
        List<ProgressService.RunParticipantOverviewRow> rows = overviewResult.getRows();
        List<ProgressService.NextTestSummaryRow> summaryRows = overviewResult.getSummaryRows();

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"run_overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,"
                    + "Goals Achieved,Total Goals,Tests Registered,Tests Passed,Test Failures,Open Failures,"
                    + "Days Since Last Attended,Registered Ahead,Status,Course Runs");
            for (ProgressService.RunParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%d,%s,%s,%s,%s,%d%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(), row.testsFailed(),
                        row.openFailures() != null ? row.openFailures().toString() : "-",
                        row.daysSinceLastAttended() != null ? row.daysSinceLastAttended().toString() : "-",
                        row.registeredAhead() ? "yes" : "",
                        row.status().label(),
                        row.courseRunCount());
            }
            return null;
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("summaryRows", summaryRows);
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
    }

    private static String safeCsv(String s) {
        if (s == null) return "";
        if (s.contains(",") || s.contains("\"") || s.contains("\n")) {
            return "\"" + s.replace("\"", "\"\"") + "\"";
        }
        return s;
    }

    // =========================================================================
    // Course run enrollments
    // =========================================================================

    @GetMapping("/courseruns/{id}/enrollments")
    public String courseRunEnrollments(
            @PathVariable String slug,
            @PathVariable Long id,
            @AuthenticationPrincipal UserDetails principal,
            Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRunWithUser(run);

        // Course participants NOT yet enrolled in this run (for the enroll select).
        Set<Long> enrolledUserIds = enrollments.stream()
                .map(e -> e.getUser().getId())
                .collect(java.util.LinkedHashSet::new, java.util.Set::add, java.util.Set::addAll);

        List<CourseUser> allParticipants = courseUserRepository.findParticipantsByCourse(course);
        List<CourseUser> availableForEnroll = allParticipants.stream()
                .filter(cu -> !enrolledUserIds.contains(cu.getUser().getId()))
                .toList();

        // All runs of this course for the move-select dropdown.
        List<CourseRun> allRuns = courseRunRepository.findByCourseOrderByStartDate(course);

        // Build a map of userId -> list of runs they can be moved to (runs they're not enrolled in, excluding current run).
        Map<Long, List<CourseRun>> moveCandidatesByUserId = new HashMap<>();
        for (User eu : enrollments.stream().map(CourseRunEnrollment::getUser).distinct().toList()) {
            // Find all runs this user is already enrolled in.
            Set<Long> enrolledRunIds = courseRunEnrollmentRepository.findByUserAndCourseId(eu, course.getId())
                    .stream()
                    .map(e -> e.getCourseRun().getId())
                    .collect(java.util.HashSet::new, java.util.Set::add, java.util.Set::addAll);
            // Candidate runs: not the current run, and not already enrolled in.
            List<CourseRun> candidates = allRuns.stream()
                    .filter(r -> !enrolledRunIds.contains(r.getId()))
                    .toList();
            moveCandidatesByUserId.put(eu.getId(), candidates);
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("availableForEnroll", availableForEnroll);
        model.addAttribute("moveCandidatesByUserId", moveCandidatesByUserId);
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments")
    @Transactional
    public String enrollParticipantInRun(
            @PathVariable String slug,
            @PathVariable Long id,
            @RequestParam("course_user_id") Long courseUserId,
            @AuthenticationPrincipal UserDetails principal,
            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseUser cu = courseUserRepository.findById(courseUserId)
                .filter(c -> c.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Check not already enrolled in this run.
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(cu.getUser(), run).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    cu.getUser().getUsername() + " is already enrolled in " + run.getTitle() + ".");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        // Determine next sequence number.
        List<CourseRunEnrollment> existing = courseRunEnrollmentRepository.findByUserAndCourseId(cu.getUser(), course.getId());
        int maxSeq = existing.stream().mapToInt(CourseRunEnrollment::getSequence).max().orElse(0);

        CourseRunEnrollment enrollment = new CourseRunEnrollment();
        enrollment.setUser(cu.getUser());
        enrollment.setCourseRun(run);
        enrollment.setSequence(maxSeq + 1);
        courseRunEnrollmentRepository.save(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + cu.getUser().getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    @PostMapping("/courseruns/{id}/enrollments/remove")
    @Transactional
    public String removeParticipantFromRun(
            @PathVariable String slug,
            @PathVariable Long id,
            @RequestParam("user_id") Long userId,
            @AuthenticationPrincipal UserDetails principal,
            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User targetUser = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseUser cu = courseUserRepository.findByUserAndCourse(targetUser, course)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findByUserAndCourseRun(targetUser, run)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        courseRunEnrollmentRepository.delete(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + targetUser.getUsername() + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    /** Move a participant from the current run to another run of the same course. */
    @PostMapping("/courseruns/{id}/enrollments/move")
    @Transactional
    public String moveParticipantToRun(
            @PathVariable String slug,
            @PathVariable Long id,
            @RequestParam("user_id") Long userId,
            @RequestParam("target_run_id") Long targetRunId,
            @AuthenticationPrincipal UserDetails principal,
            RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        if (!ctx.canInstruct()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    "Only instructors can change enrollments.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
        }

        CourseRun sourceRun = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRun targetRun = courseRunRepository.findById(targetRunId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User targetUser = userRepository.findById(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Find and remove the source enrollment.
        CourseRunEnrollment sourceEnrollment = courseRunEnrollmentRepository.findByUserAndCourseRun(targetUser, sourceRun)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        courseRunEnrollmentRepository.delete(sourceEnrollment);

        // Create enrollment in target run if not already there.
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(targetUser, targetRun).isEmpty()) {
            List<CourseRunEnrollment> existing = courseRunEnrollmentRepository.findByUserAndCourseId(targetUser, course.getId());
            int maxSeq = existing.stream().mapToInt(CourseRunEnrollment::getSequence).max().orElse(0);
            CourseRunEnrollment newEnrollment = new CourseRunEnrollment();
            newEnrollment.setUser(targetUser);
            newEnrollment.setCourseRun(targetRun);
            newEnrollment.setSequence(maxSeq + 1);
            courseRunEnrollmentRepository.save(newEnrollment);
        }

        redirectAttributes.addFlashAttribute("successMessage",
                "Moved " + targetUser.getUsername() + " to " + targetRun.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments/";
    }

    // =========================================================================
    // Course run create / edit
    // =========================================================================

    private List<User> instructorCandidates(Course course, User assigned) {
        Map<Long, User> byId = new LinkedHashMap<>();
        for (User u : userRepository.findByIsStaffTrue()) {
            byId.put(u.getId(), u);
        }
        for (CourseUser cu : courseUserRepository.findInstructorsByCourse(course)) {
            byId.put(cu.getUser().getId(), cu.getUser());
        }
        if (assigned != null) {
            byId.putIfAbsent(assigned.getId(), assigned);
        }
        List<User> list = new ArrayList<>(byId.values());
        list.sort(Comparator.comparing(User::getUsername, String.CASE_INSENSITIVE_ORDER));
        return list;
    }

    private Map<String, String> formData(CourseRun run) {
        Map<String, String> form = new LinkedHashMap<>();
        form.put("title", run.getTitle());
        form.put("semester", run.getSemester());
        form.put("studyProgram", run.getStudyProgram());
        form.put("courseLevel", run.getCourseLevel());
        form.put("instructorId", run.getInstructor() == null ? null : run.getInstructor().getId().toString());
        form.put("status", run.getStatus() == null ? "active" : run.getStatus());
        form.put("startDate", run.getStartDate() == null ? null : run.getStartDate().toString());
        form.put("endDate", run.getEndDate() == null ? null : run.getEndDate().toString());
        form.put("weeks", String.valueOf(run.getWeeks()));
        form.put("excludedWeeks", run.getExcludedWeeks());
        form.put("testDateCount", String.valueOf(run.getTestDateCount()));
        return form;
    }

    /** Rebuilds the form view map from raw submitted params, to redisplay after a rejection. */
    private Map<String, String> formFromParams(Map<String, String> params) {
        Map<String, String> form = new LinkedHashMap<>();
        form.put("title", params.get("title"));
        form.put("semester", params.get("semester"));
        form.put("studyProgram", params.get("study_program"));
        form.put("courseLevel", params.get("course_level"));
        form.put("instructorId", params.get("instructor"));
        form.put("status", params.getOrDefault("status", "active"));
        form.put("startDate", params.get("start_date"));
        form.put("endDate", params.get("end_date"));
        form.put("weeks", params.getOrDefault("weeks", "12"));
        form.put("excludedWeeks", params.get("excluded_weeks"));
        form.put("testDateCount", params.getOrDefault("test_date_count", "6"));
        return form;
    }

    @GetMapping("/courseruns/new")
    public String newCourseRunForm(@PathVariable String slug,
                                   @AuthenticationPrincipal UserDetails principal,
                                   Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, null));
        model.addAttribute("heading", "Create course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/new")
    @Transactional
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam Map<String, String> params,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = new CourseRun();
        run.setCourse(course);
        String error = applyForm(run, params, course);
        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, null));
            model.addAttribute("heading", "Create course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/new/");
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
        }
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
        model.addAttribute("form", formData(run));
        model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
        model.addAttribute("heading", "Edit course run");
        model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
        model.addAttribute("currentUser", user);
        return "courses/course_run_form";
    }

    @PostMapping("/courseruns/{id}/edit")
    @Transactional
    public String updateCourseRun(@PathVariable String slug,
                                  @PathVariable Long id,
                                  @RequestParam Map<String, String> params,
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

        String error = applyForm(run, params, course);
        if (error != null) {
            model.addAttribute("ctx", ctx);
            model.addAttribute("course", course);
            model.addAttribute("form", formFromParams(params));
            model.addAttribute("candidates", instructorCandidates(course, run.getInstructor()));
            model.addAttribute("heading", "Edit course run");
            model.addAttribute("formAction", "/courses/" + slug + "/instructor/courseruns/" + id + "/edit/");
            model.addAttribute("errorMessage", error);
            model.addAttribute("currentUser", user);
            return "courses/course_run_form";
        }
        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
    }

    /**
     * Applies submitted form values to the run. Returns an error message if the
     * submission is rejected (and leaves the run unsaved), or null on success.
     */
    private String applyForm(CourseRun run, Map<String, String> params, Course course) {
        String status = trimToNull(params.get("status"));
        if (status == null) status = "active";
        status = status.toLowerCase();

        // The semester format rule rejects a malformed value. An unset semester is
        // left as-is (it stays an unfilled identity attribute, not a format error);
        // a Demo run is exempt from the rule entirely (Requirement 7).
        String semester = trimToNull(params.get("semester"));
        if (!"demo".equals(status) && semester != null && !SEMESTER_PATTERN.matcher(semester).matches()) {
            return SEMESTER_ERROR;
        }

        run.setTitle(orEmpty(params.get("title")));
        run.setSemester(semester);
        run.setStudyProgram(trimToNull(params.get("study_program")));
        run.setCourseLevel(trimToNull(params.get("course_level")));
        run.setStatus(status);

        String instructorId = trimToNull(params.get("instructor"));
        if (instructorId == null) {
            run.setInstructor(null);
        } else {
            userRepository.findById(Long.parseLong(instructorId)).ifPresent(run::setInstructor);
        }

        String startDate = trimToNull(params.get("start_date"));
        if (startDate != null) run.setStartDate(LocalDate.parse(startDate));
        String endDate = trimToNull(params.get("end_date"));
        if (endDate != null) run.setEndDate(LocalDate.parse(endDate));

        String weeks = trimToNull(params.get("weeks"));
        if (weeks != null) run.setWeeks(Integer.parseInt(weeks));

        String excluded = trimToNull(params.get("excluded_weeks"));
        run.setExcludedWeeks(normalizeExcludedWeeks(excluded));

        String testDateCount = trimToNull(params.get("test_date_count"));
        if (testDateCount != null) run.setTestDateCount(Integer.parseInt(testDateCount));

        // Start/end dates are not identity attributes and a run may be created
        // without them; the columns are non-null, so fall back to sensible values
        // rather than reject the run.
        if (run.getStartDate() == null) run.setStartDate(LocalDate.now());
        if (run.getEndDate() == null) run.setEndDate(run.getStartDate().plusWeeks(Math.max(run.getWeeks(), 1)));

        return null;
    }

    private static String trimToNull(String s) {
        if (s == null) return null;
        String t = s.trim();
        return t.isEmpty() ? null : t;
    }

    private static String orEmpty(String s) {
        return s == null ? "" : s.trim();
    }

    private static String normalizeExcludedWeeks(String raw) {
        if (raw == null) return "[]";
        List<String> nums = new ArrayList<>();
        for (String part : raw.split("[,\\s\\[\\]]+")) {
            String p = part.trim();
            if (p.isEmpty()) continue;
            try {
                nums.add(String.valueOf(Integer.parseInt(p)));
            } catch (NumberFormatException ignored) {}
        }
        return "[" + String.join(", ", nums) + "]";
    }

    @GetMapping("/courseruns/{id}/schedule")
    public String courseRunSchedule(@PathVariable String slug,
                                    @PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);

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
    // Student detail (read-only)
    // =========================================================================

    /** View model for the student detail page. */
    public static class StudentDetail {
        final User user;
        final String pace;
        final int unitsStarted;
        final int unitsCompleted;
        final int totalUnits;
        final int testsRegistered;
        final int testsPassed;
        final int testsFailed;
        final Integer openFailures;
        final Integer daysSinceLastAttended;
        final boolean registeredAhead;
        final ProgressService.ParticipantStatus status;
        final long courseRunCount;
        final de.pacer.domain.Test nextTest;

        StudentDetail(User user, String pace, int unitsStarted, int unitsCompleted,
                      int totalUnits, int testsRegistered, int testsPassed, int testsFailed,
                      Integer openFailures, Integer daysSinceLastAttended, boolean registeredAhead,
                      ProgressService.ParticipantStatus status, long courseRunCount,
                      de.pacer.domain.Test nextTest) {
            this.user = user;
            this.pace = pace;
            this.unitsStarted = unitsStarted;
            this.unitsCompleted = unitsCompleted;
            this.totalUnits = totalUnits;
            this.testsRegistered = testsRegistered;
            this.testsPassed = testsPassed;
            this.testsFailed = testsFailed;
            this.openFailures = openFailures;
            this.daysSinceLastAttended = daysSinceLastAttended;
            this.registeredAhead = registeredAhead;
            this.status = status;
            this.courseRunCount = courseRunCount;
            this.nextTest = nextTest;
        }
    }

    /** DTO for a course-run enrollment row on the student detail page. */
    public static class StudentRunRow {
        final CourseRun run;
        final int sequence;

        StudentRunRow(CourseRun run, int sequence) {
            this.run = run;
            this.sequence = sequence;
        }
    }

    /** DTO for a unit-progress row on the student detail page. */
    public static class StudentUnitRow {
        final Unit unit;
        final boolean finished;
        final java.time.LocalDateTime startedAt;
        final java.time.LocalDateTime finishedAt;

        StudentUnitRow(Unit unit, boolean finished, java.time.LocalDateTime startedAt, java.time.LocalDateTime finishedAt) {
            this.unit = unit;
            this.finished = finished;
            this.startedAt = startedAt;
            this.finishedAt = finishedAt;
        }
    }

    /** DTO for a test-history row on the student detail page. */
    public static class StudentTestRow {
        final de.pacer.domain.Test test;
        final java.time.LocalDateTime testDate;
        final Boolean attended;
        final Double percentage;
        final Boolean passed;
        final String notes;
        final boolean hasResult;

        StudentTestRow(de.pacer.domain.Test test, java.time.LocalDateTime testDate,
                       Boolean attended, Double percentage, Boolean passed, String notes, boolean hasResult) {
            this.test = test;
            this.testDate = testDate;
            this.attended = attended;
            this.percentage = percentage;
            this.passed = passed;
            this.notes = notes;
            this.hasResult = hasResult;
        }
    }

    @GetMapping("/student")
    @org.springframework.transaction.annotation.Transactional(readOnly = true)
    public String studentDetail(@PathVariable String slug,
                                @RequestParam Long userId,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User instructorUser = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(instructorUser, course);
        requireInstructor(ctx);

        // Look up the student's CourseUser record to get their pace.
        de.pacer.domain.CourseUser cu = courseUserRepository.findByUserAndCourse(
                userRepository.findById(userId)
                        .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND)),
                course).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User student = cu.getUser();
        String pace = cu.getPace();

        // --- Unit progress ---
        java.util.List<de.pacer.domain.UnitProgress> unitProgresses =
                unitProgressRepository.findByUserAndCourseIdFetchUnit(student, course.getId());
        java.util.Map<Long, de.pacer.domain.UnitProgress> progressByUnitId = new HashMap<>();
        for (de.pacer.domain.UnitProgress up : unitProgresses) {
            progressByUnitId.put(up.getUnit().getId(), up);
        }

        int started = 0, completed = 0;
        for (de.pacer.domain.UnitProgress up : unitProgresses) {
            if (up.getStartedAt() != null) started++;
            if (up.getFinishedAt() != null) completed++;
        }

        // --- Unit rows (finished and in-progress) ---
        java.util.List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        java.util.List<StudentUnitRow> unitRows = new ArrayList<>();
        for (Unit unit : units) {
            de.pacer.domain.UnitProgress up = progressByUnitId.get(unit.getId());
            if (up != null && up.getStartedAt() != null) {
                boolean finished = up.getFinishedAt() != null;
                unitRows.add(new StudentUnitRow(up.getUnit(), finished, up.getStartedAt(), up.getFinishedAt()));
            }
        }

        // --- Test registrations and results ---
        java.util.List<de.pacer.domain.TestRegistration> registrations =
                testRegistrationRepository.findByUserAndCourseId(student, course.getId());
        java.util.Set<Long> passedTestIds = new HashSet<>();
        int totalFailedSittings = 0;
        java.util.Map<Long, Integer> failedSittingsByTestId = new HashMap<>();
        java.time.LocalDateTime lastAttendedDate = null;
        boolean hasFutureRegistration = false;
        java.time.LocalDate today = java.time.LocalDate.now();

        for (de.pacer.domain.TestRegistration tr : registrations) {
            java.util.Optional<de.pacer.domain.TestResult> result2 = testResultRepository.findByTestRegistration(tr);
            if (result2.isPresent()) {
                de.pacer.domain.TestResult tr2 = result2.get();
                if (tr2.isAttended()) {
                    java.time.LocalDateTime scheduledAt = tr.getTestDate().getScheduledAt();
                    if (lastAttendedDate == null || scheduledAt.isAfter(lastAttendedDate)) {
                        lastAttendedDate = scheduledAt;
                    }
                    if (Boolean.TRUE.equals(tr2.getPassed())) {
                        passedTestIds.add(tr.getTest().getId());
                    } else if (Boolean.FALSE.equals(tr2.getPassed())) {
                        totalFailedSittings++;
                        failedSittingsByTestId.merge(tr.getTest().getId(), 1, Integer::sum);
                    }
                }
            }
            java.time.LocalDate regDate = tr.getTestDate().getScheduledAt().toLocalDate();
            if (regDate.isAfter(today)) {
                hasFutureRegistration = true;
            }
        }

        int testsRegistered = (int) registrations.stream().map(r -> r.getTest().getId()).distinct().count();
        int testsPassed = passedTestIds.size();

        // Next test (first not-yet-passed).
        de.pacer.domain.Test nextTestObj = progressService.findNextNotYetPassedTest(course, student);

        // Open failures.
        Integer openFailures = null;
        if (nextTestObj != null) {
            openFailures = failedSittingsByTestId.getOrDefault(nextTestObj.getId(), 0);
        }

        // Days since last attended.
        Integer daysSinceLastAttended = null;
        if (lastAttendedDate != null) {
            daysSinceLastAttended = (int) java.time.Duration.between(
                    lastAttendedDate.toLocalDate().atStartOfDay(),
                    today.atStartOfDay()).toDays();
        }

        // Course run count (non-demo).
        long courseRunCount = courseRunEnrollmentRepository.countNonDemoRunsForUserAndCourse(student, course.getId());

        // Overall status calculation.
        java.util.Map<Long, java.time.LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, pace, student);
        java.time.LocalDateTime now = java.time.LocalDateTime.now();
        int unitsOverdue = 0;
        for (Unit unit : units) {
            ProgressService.UnitStatus ustatus = progressService.calculateUnitStatus(
                    progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
            if (ustatus == ProgressService.UnitStatus.OVERDUE || ustatus == ProgressService.UnitStatus.BEHIND) {
                unitsOverdue++;
            }
        }

        java.util.Map<Long, java.time.LocalDateTime> testSchedule = progressService.buildTestSchedule(course, pace, student);
        java.util.Map<Long, de.pacer.domain.TestRegistration> regByTestId = new HashMap<>();
        for (de.pacer.domain.TestRegistration tr : registrations) {
            regByTestId.putIfAbsent(tr.getTest().getId(), tr);
        }
        int testsOverdueCount = 0;
        java.util.List<de.pacer.domain.Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
        for (de.pacer.domain.Test test : tests) {
            de.pacer.domain.TestRegistration reg = regByTestId.get(test.getId());
            de.pacer.domain.TestResult result2 = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
            ProgressService.TestStatus tstatus = progressService.calculateTestStatus(reg, result2, testSchedule.get(test.getId()), now);
            if (tstatus == ProgressService.TestStatus.OVERDUE || tstatus == ProgressService.TestStatus.FAILED) {
                testsOverdueCount++;
            }
        }

        ProgressService.ParticipantStatus overall;
        if (unitsOverdue >= 4 || testsOverdueCount >= 2) {
            overall = ProgressService.ParticipantStatus.RED;
        } else if (unitsOverdue >= 2 || testsOverdueCount >= 1) {
            overall = ProgressService.ParticipantStatus.YELLOW;
        } else {
            overall = ProgressService.ParticipantStatus.GREEN;
        }

        StudentDetail detail = new StudentDetail(
                student, pace, started, completed, units.size(),
                (int) testsRegistered, testsPassed, totalFailedSittings,
                openFailures, daysSinceLastAttended, hasFutureRegistration,
                overall, courseRunCount, nextTestObj);

        // --- Course run enrollments ---
        java.util.List<CourseRunEnrollment> enrollments =
                courseRunEnrollmentRepository.findByUserAndCourseId(student, course.getId());
        java.util.List<StudentRunRow> runRows = new ArrayList<>();
        for (CourseRunEnrollment enrollment : enrollments) {
            CourseRun run = enrollment.getCourseRun();
            runRows.add(new StudentRunRow(run, enrollment.getSequence()));
        }

        // --- Test history rows ---
        java.util.List<StudentTestRow> testHistoryRows = new ArrayList<>();
        for (de.pacer.domain.TestRegistration tr : registrations) {
            java.util.Optional<de.pacer.domain.TestResult> result = testResultRepository.findByTestRegistration(tr);
            if (result.isPresent()) {
                de.pacer.domain.TestResult tr2 = result.get();
                testHistoryRows.add(new StudentTestRow(
                        tr.getTest(), tr.getTestDate().getScheduledAt(),
                        tr2.isAttended() ? Boolean.TRUE : Boolean.FALSE,
                        tr2.getPercentage(), tr2.getPassed(), tr2.getNotes(), true));
            } else {
                testHistoryRows.add(new StudentTestRow(
                        tr.getTest(), tr.getTestDate().getScheduledAt(),
                        null, null, null, null, false));
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("detail", detail);
        model.addAttribute("runRows", runRows);
        model.addAttribute("unitRows", unitRows);
        model.addAttribute("testHistoryRows", testHistoryRows);
        model.addAttribute("currentUser", instructorUser);
        return "courses/student_detail";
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

        // All course tests (for select dropdowns)
        List<Test> allTests = testRepository.findByCourseOrderByRunningNumber(course);

        // All participants of the course (for "add walk-in" — backend enforces no duplicates)
        List<CourseUser> allParticipants = courseUserRepository.findNonStaffParticipantsByCourse(course);

        // Next not-yet-passed test for each participant and for each registered participant
        Map<Long, Test> nextNotPassedByUserId = new HashMap<>();
        for (CourseUser cu : allParticipants) {
            Test nxt = progressService.findNextNotYetPassedTest(course, cu.getUser());
            if (nxt != null) nextNotPassedByUserId.put(cu.getUser().getId(), nxt);
        }
        // Also compute for registered participants (for "change test" default)
        Set<Long> seenRegisteredUserIds = new HashSet<>();
        for (TestRegistration reg : registrations) {
            if (seenRegisteredUserIds.add(reg.getUser().getId())) {
                Test nxt = progressService.findNextNotYetPassedTest(course, reg.getUser());
                if (nxt != null) nextNotPassedByUserId.put(reg.getUser().getId(), nxt);
            }
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("testDate", testDate);
        model.addAttribute("registrations", registrations);
        model.addAttribute("results", resultByRegistrationId);
        model.addAttribute("allTests", allTests);
        model.addAttribute("allParticipants", allParticipants);
        model.addAttribute("nextNotPassedByUserId", nextNotPassedByUserId);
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

            // Only set percentage if a score was entered; leaving blank preserves null.
            if (percentage != null) {
                result.setPercentage(percentage);
            }

            // "unset" explicitly clears passed; "" means don't touch it.
            String passedStr = params.get(prefix + "passed");
            if ("unset".equals(passedStr)) {
                result.setPassed(null);
            } else if (passedStr != null && !passedStr.isBlank()) {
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

    // =========================================================================
    // Add walk-in participant
    // =========================================================================

    @PostMapping("/test-dates/{id}/results/add")
    @Transactional
    public String addWalkIn(@PathVariable String slug,
                            @PathVariable Long id,
                            @RequestParam("participant_id") Long participantUserId,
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

        User participant = userRepository.findById(participantUserId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Resolve which test to register for. If none chosen, use next not-yet-passed.
        Test targetTest;
        if (testId != null) {
            targetTest = testRepository.findById(testId)
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        } else {
            targetTest = progressService.findNextNotYetPassedTest(course, participant);
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "No default test available for " + participant.getUsername()
                                + ". Please choose a specific test.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        // Check for duplicate registration
        if (testRegistrationRepository.findByUserAndTestAndTestDate(participant, targetTest, testDate).isPresent()) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    participant.getUsername() + " is already registered for "
                            + targetTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        TestRegistration registration = new TestRegistration();
        registration.setUser(participant);
        registration.setTest(targetTest);
        registration.setTestDate(testDate);
        testRegistrationRepository.save(registration);

        redirectAttributes.addFlashAttribute("successMessage",
                participant.getUsername() + " registered for " + targetTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }

    // =========================================================================
    // Change registration's test
    // =========================================================================

    @PostMapping("/test-dates/{id}/results/change-test")
    @Transactional
    public String changeRegistrationTest(@PathVariable String slug,
                                         @PathVariable Long id,
                                         @RequestParam("registration_id") Long registrationId,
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

        TestRegistration registration = testRegistrationRepository.findById(registrationId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        // Resolve which test to change to. If none chosen, use next not-yet-passed.
        Test targetTest;
        if (testId != null) {
            targetTest = testRepository.findById(testId)
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        } else {
            targetTest = progressService.findNextNotYetPassedTest(course, registration.getUser());
            if (targetTest == null) {
                redirectAttributes.addFlashAttribute("errorMessage",
                        "No default test available for " + registration.getUser().getUsername()
                                + ". Please choose a specific test.");
                return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
            }
        }

        // Check for duplicate — if the same user is already registered for that test on this date
        Optional<TestRegistration> existing = testRegistrationRepository
                .findByUserAndTestAndTestDate(registration.getUser(), targetTest, testDate);
        if (existing.isPresent() && !existing.get().getId().equals(registration.getId())) {
            redirectAttributes.addFlashAttribute("errorMessage",
                    registration.getUser().getUsername() + " is already registered for "
                            + targetTest.getTitle() + " on this date.");
            return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
        }

        // Change the test — leaves score, pass/fail, attendance, and note intact.
        registration.setTest(targetTest);
        testRegistrationRepository.save(registration);

        redirectAttributes.addFlashAttribute("successMessage",
                registration.getUser().getUsername() + "'s registration changed to "
                        + targetTest.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
