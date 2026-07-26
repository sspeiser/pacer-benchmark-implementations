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
    private final TestRepository testRepository;
    private final LearningGoalRepository learningGoalRepository;
    private final UnitProgressRepository unitProgressRepository;
    private final LearningGoalProgressRepository learningGoalProgressRepository;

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
                                TestRepository testRepository,
                                LearningGoalRepository learningGoalRepository,
                                UnitProgressRepository unitProgressRepository,
                                LearningGoalProgressRepository learningGoalProgressRepository) {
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
        this.testRepository = testRepository;
        this.learningGoalRepository = learningGoalRepository;
        this.unitProgressRepository = unitProgressRepository;
        this.learningGoalProgressRepository = learningGoalProgressRepository;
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

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participantCount", participantCount);
        model.addAttribute("pendingRequests", pendingRequests);
        model.addAttribute("runs", runs);
        model.addAttribute("instructorRuns", instructorRuns);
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
        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("requests", requests);
        model.addAttribute("instructorRuns", instructorRuns);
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
        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("participants", participants);
        model.addAttribute("instructorRuns", instructorRuns);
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

    @GetMapping("/courseruns")
    public String listCourseRuns(@PathVariable String slug,
                                 @RequestParam(required = false, defaultValue = "all") String status,
                                 @AuthenticationPrincipal UserDetails principal,
                                 Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs;
        if ("all".equals(status)) {
            runs = courseRunRepository.findByCourseWithInstructor(course);
        } else {
            runs = courseRunRepository.findByCourseAndStatusWithInstructor(course, status);
        }

        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, List<TestDate>> testDatesByCourseRunId = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();
        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), courseRunEnrollmentRepository.countByCourseRun(run));
            List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
            testDatesByCourseRunId.put(run.getId(), testDates);
            testDateCounts.put(run.getId(), testDates.size());
        }

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDatesByCourseRunId", testDatesByCourseRunId);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("statusFilter", status);
        model.addAttribute("instructorRuns", instructorRuns);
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

        List<User> staffUsers = userRepository.findAllStaffUsers();
        List<User> courseInstructors = courseUserRepository.findInstructorsByCourse(course)
                .stream().map(CourseUser::getUser).toList();
        Set<Long> seen = new HashSet<>();
        List<User> candidates = new ArrayList<>();
        for (User u : staffUsers) {
            if (!seen.contains(u.getId())) {
                candidates.add(u);
                seen.add(u.getId());
            }
        }
        for (User u : courseInstructors) {
            if (!seen.contains(u.getId())) {
                candidates.add(u);
                seen.add(u.getId());
            }
        }
        candidates.sort((a, b) -> a.getUsername().compareTo(b.getUsername()));

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", new CourseRun());
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("instructorRuns", instructorRuns);
        model.addAttribute("currentUser", user);
        return "courses/create_course_run";
    }

    @PostMapping("/courseruns/new")
    public String createCourseRun(@PathVariable String slug,
                                  @RequestParam String title,
                                  @RequestParam(required = false) String semester,
                                  @RequestParam(required = false) String study_program,
                                  @RequestParam(required = false) String course_level,
                                  @RequestParam(required = false) Long instructor,
                                  @RequestParam(defaultValue = "active") String status,
                                  @RequestParam String start_date,
                                  @RequestParam String end_date,
                                  @RequestParam(defaultValue = "12") int weeks,
                                  @RequestParam(required = false) String excluded_weeks,
                                  @RequestParam(defaultValue = "6") int test_date_count,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model,
                                  RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        // Validate semester format (unless Demo run)
        if (!status.equals("demo") && semester != null && !semester.isEmpty()) {
            if (!semester.matches("^\\d{4}-(SS|WS)$")) {
                List<User> staffUsers = userRepository.findAllStaffUsers();
                List<User> courseInstructors = courseUserRepository.findInstructorsByCourse(course)
                        .stream().map(CourseUser::getUser).toList();
                Set<Long> seen = new HashSet<>();
                List<User> candidates = new ArrayList<>();
                for (User u : staffUsers) {
                    if (!seen.contains(u.getId())) {
                        candidates.add(u);
                        seen.add(u.getId());
                    }
                }
                for (User u : courseInstructors) {
                    if (!seen.contains(u.getId())) {
                        candidates.add(u);
                        seen.add(u.getId());
                    }
                }
                candidates.sort((a, b) -> a.getUsername().compareTo(b.getUsername()));

                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                model.addAttribute("instructorCandidates", candidates);
                model.addAttribute("error", "Semester must look like 2026-WS or 2026-SS.");
                model.addAttribute("currentUser", user);
                return "courses/create_course_run";
            }
        }

        CourseRun run = new CourseRun();
        run.setCourse(course);
        run.setTitle(title);
        run.setSemester(semester != null && !semester.isEmpty() ? semester : null);
        run.setStudyProgram(study_program != null && !study_program.isEmpty() ? study_program : null);
        run.setCourseLevel(course_level != null && !course_level.isEmpty() ? course_level : null);
        if (instructor != null) {
            User inst = userRepository.findById(instructor)
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
            run.setInstructor(inst);
        }
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(start_date));
        run.setEndDate(LocalDate.parse(end_date));
        run.setWeeks(weeks);
        if (excluded_weeks != null && !excluded_weeks.isEmpty()) {
            run.setExcludedWeeks(excluded_weeks);
        }
        run.setTestDateCount(test_date_count);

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

        List<User> staffUsers = userRepository.findAllStaffUsers();
        List<User> courseInstructors = courseUserRepository.findInstructorsByCourse(course)
                .stream().map(CourseUser::getUser).toList();
        Set<Long> seen = new HashSet<>();
        List<User> candidates = new ArrayList<>();
        for (User u : staffUsers) {
            if (!seen.contains(u.getId())) {
                candidates.add(u);
                seen.add(u.getId());
            }
        }
        for (User u : courseInstructors) {
            if (!seen.contains(u.getId())) {
                candidates.add(u);
                seen.add(u.getId());
            }
        }
        candidates.sort((a, b) -> a.getUsername().compareTo(b.getUsername()));

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorCandidates", candidates);
        model.addAttribute("instructorRuns", instructorRuns);
        model.addAttribute("currentUser", user);
        return "courses/edit_course_run";
    }

    @PostMapping("/courseruns/{id}/edit")
    public String editCourseRun(@PathVariable String slug,
                                @PathVariable Long id,
                                @RequestParam String title,
                                @RequestParam(required = false) String semester,
                                @RequestParam(required = false) String study_program,
                                @RequestParam(required = false) String course_level,
                                @RequestParam(required = false) Long instructor,
                                @RequestParam(defaultValue = "active") String status,
                                @RequestParam String start_date,
                                @RequestParam String end_date,
                                @RequestParam(defaultValue = "12") int weeks,
                                @RequestParam(required = false) String excluded_weeks,
                                @RequestParam(defaultValue = "6") int test_date_count,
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

        // Validate semester format (unless Demo run)
        if (!status.equals("demo") && semester != null && !semester.isEmpty()) {
            if (!semester.matches("^\\d{4}-(SS|WS)$")) {
                List<User> staffUsers = userRepository.findAllStaffUsers();
                List<User> courseInstructors = courseUserRepository.findInstructorsByCourse(course)
                        .stream().map(CourseUser::getUser).toList();
                Set<Long> seen = new HashSet<>();
                List<User> candidates = new ArrayList<>();
                for (User u : staffUsers) {
                    if (!seen.contains(u.getId())) {
                        candidates.add(u);
                        seen.add(u.getId());
                    }
                }
                for (User u : courseInstructors) {
                    if (!seen.contains(u.getId())) {
                        candidates.add(u);
                        seen.add(u.getId());
                    }
                }
                candidates.sort((a, b) -> a.getUsername().compareTo(b.getUsername()));

                model.addAttribute("ctx", ctx);
                model.addAttribute("course", course);
                model.addAttribute("run", run);
                model.addAttribute("instructorCandidates", candidates);
                model.addAttribute("error", "Semester must look like 2026-WS or 2026-SS.");
                model.addAttribute("currentUser", user);
                return "courses/edit_course_run";
            }
        }

        run.setTitle(title);
        run.setSemester(semester != null && !semester.isEmpty() ? semester : null);
        run.setStudyProgram(study_program != null && !study_program.isEmpty() ? study_program : null);
        run.setCourseLevel(course_level != null && !course_level.isEmpty() ? course_level : null);
        if (instructor != null) {
            User inst = userRepository.findById(instructor)
                    .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
            run.setInstructor(inst);
        } else {
            run.setInstructor(null);
        }
        run.setStatus(status);
        run.setStartDate(LocalDate.parse(start_date));
        run.setEndDate(LocalDate.parse(end_date));
        run.setWeeks(weeks);
        if (excluded_weeks != null && !excluded_weeks.isEmpty()) {
            run.setExcludedWeeks(excluded_weeks);
        }
        run.setTestDateCount(test_date_count);

        courseRunRepository.save(run);
        redirectAttributes.addFlashAttribute("successMessage", "Course run updated.");
        return "redirect:/courses/" + slug + "/instructor/courseruns/";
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

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);
        List<User> enrolledUsers = enrollments.stream().map(CourseRunEnrollment::getUser).toList();

        List<ProgressService.ParticipantOverviewRow> rows = new ArrayList<>();
        if (!enrolledUsers.isEmpty()) {
            List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
            List<Test> tests = testRepository.findByCourseOrderByRunningNumber(course);
            int totalUnits = units.size();
            LocalDateTime now = LocalDateTime.now();

            int totalGoals = 0;
            Map<Long, Integer> goalCountByUnit = new HashMap<>();
            for (Unit unit : units) {
                int count = learningGoalRepository.findByUnitOrderByDisplayOrder(unit).size();
                goalCountByUnit.put(unit.getId(), count);
                totalGoals += count;
            }

            for (User enrolledUser : enrolledUsers) {
                CourseUser cu = courseUserRepository.findByUserAndCourse(enrolledUser, course).orElse(null);
                String pace = cu != null ? cu.getPace() : "normal";

                List<UnitProgress> unitProgresses = unitProgressRepository.findByUserAndCourseIdFetchUnit(enrolledUser, course.getId());
                Map<Long, UnitProgress> progressByUnitId = new HashMap<>();
                int started = 0, completed = 0;
                for (UnitProgress up : unitProgresses) {
                    progressByUnitId.put(up.getUnit().getId(), up);
                    if (up.getStartedAt() != null) started++;
                    if (up.getFinishedAt() != null) completed++;
                }

                List<LearningGoalProgress> goalProgresses = learningGoalProgressRepository.findByUserAndCourseId(enrolledUser, course.getId());
                int goalsAchieved = goalProgresses.size();

                List<TestRegistration> registrations = testRegistrationRepository.findByUserAndCourseId(enrolledUser, course.getId());
                Map<Long, TestRegistration> registrationByTestId = new HashMap<>();
                int registered = registrations.size();
                int passed = 0;
                for (TestRegistration tr : registrations) {
                    registrationByTestId.put(tr.getTest().getId(), tr);
                    Optional<TestResult> result = testResultRepository.findByTestRegistration(tr);
                    if (result.isPresent() && Boolean.TRUE.equals(result.get().getPassed())) passed++;
                }

                Map<Long, LocalDateTime> unitSchedule = progressService.buildUnitSchedule(course, pace, enrolledUser);
                int unitsOverdue = 0;
                for (Unit unit : units) {
                    ProgressService.UnitStatus status = progressService.calculateUnitStatus(progressByUnitId.get(unit.getId()), unitSchedule.get(unit.getId()), now);
                    if (status == ProgressService.UnitStatus.OVERDUE || status == ProgressService.UnitStatus.BEHIND) unitsOverdue++;
                }

                Map<Long, LocalDateTime> testSchedule = progressService.buildTestSchedule(course, pace, enrolledUser);
                int testsOverdue = 0;
                for (Test test : tests) {
                    TestRegistration reg = registrationByTestId.get(test.getId());
                    TestResult result = reg == null ? null : testResultRepository.findByTestRegistration(reg).orElse(null);
                    ProgressService.TestStatus status = progressService.calculateTestStatus(reg, result, testSchedule.get(test.getId()), now);
                    if (status == ProgressService.TestStatus.OVERDUE || status == ProgressService.TestStatus.FAILED) testsOverdue++;
                }

                ProgressService.ParticipantStatus overall;
                if (unitsOverdue >= 4 || testsOverdue >= 2) {
                    overall = ProgressService.ParticipantStatus.RED;
                } else if (unitsOverdue >= 2 || testsOverdue >= 1) {
                    overall = ProgressService.ParticipantStatus.YELLOW;
                } else {
                    overall = ProgressService.ParticipantStatus.GREEN;
                }

                rows.add(new ProgressService.ParticipantOverviewRow(enrolledUser, pace, started, completed, totalUnits,
                        goalsAchieved, totalGoals, registered, passed, overall));
            }
        }

        if ("csv".equals(format)) {
            response.setContentType("text/csv");
            response.setHeader("Content-Disposition", "attachment; filename=\"overview.csv\"");
            PrintWriter writer = response.getWriter();
            writer.println("Name,Email,Pace,Units Started,Units Completed,Total Units,Goals Achieved,Total Goals,Tests Registered,Tests Passed,Status");
            for (ProgressService.ParticipantOverviewRow row : rows) {
                writer.printf("%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%s%n",
                        row.user().getDisplayName(), row.user().getEmail(), row.pace(),
                        row.unitsStarted(), row.unitsCompleted(), row.totalUnits(),
                        row.goalsAchieved(), row.totalGoals(),
                        row.testsRegistered(), row.testsPassed(),
                        row.status().label());
            }
            return null;
        }

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("rows", rows);
        model.addAttribute("instructorRuns", instructorRuns);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/course_run_overview";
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
        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);
        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("instructorRuns", instructorRuns);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
    }

    // =========================================================================
    // Course run enrollments
    // =========================================================================

    @GetMapping("/courseruns/{id}/enrollments")
    public String courseRunEnrollments(@PathVariable String slug,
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

        List<CourseRunEnrollment> enrollments = courseRunEnrollmentRepository.findByCourseRun(run);
        Set<Long> enrolledUserIds = enrollments.stream().map(e -> e.getUser().getId()).collect(Collectors.toSet());

        List<CourseUser> allCourseParticipants = courseUserRepository.findParticipantsByCourse(course);
        List<CourseUser> availableToEnroll = allCourseParticipants.stream()
                .filter(cu -> !enrolledUserIds.contains(cu.getUser().getId()))
                .toList();

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("enrollments", enrollments);
        model.addAttribute("availableToEnroll", availableToEnroll);
        model.addAttribute("instructorRuns", instructorRuns);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/course_run_enrollments";
    }

    @PostMapping("/courseruns/{id}/enroll")
    public String enrollInRun(@PathVariable String slug,
                             @PathVariable Long id,
                             @RequestParam Long course_user_id,
                             @AuthenticationPrincipal UserDetails principal,
                             RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseUser courseUser = courseUserRepository.findById(course_user_id)
                .filter(cu -> cu.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        User enrolledUser = courseUser.getUser();
        if (courseRunEnrollmentRepository.findByUserAndCourseRun(enrolledUser, run).isEmpty()) {
            CourseRunEnrollment enrollment = new CourseRunEnrollment();
            enrollment.setUser(enrolledUser);
            enrollment.setCourseRun(run);
            enrollment.setEnrolledAt(LocalDateTime.now());
            courseRunEnrollmentRepository.save(enrollment);
        }

        redirectAttributes.addFlashAttribute("successMessage",
                "Enrolled " + enrolledUser.getUsername() + " in " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
    }

    @PostMapping("/courseruns/{id}/enrollments/{enrollmentId}/remove")
    public String removeFromRun(@PathVariable String slug,
                               @PathVariable Long id,
                               @PathVariable Long enrollmentId,
                               @AuthenticationPrincipal UserDetails principal,
                               RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        CourseRun run = courseRunRepository.findWithCourseById(id)
                .filter(r -> r.getCourse().getId().equals(course.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        CourseRunEnrollment enrollment = courseRunEnrollmentRepository.findById(enrollmentId)
                .filter(e -> e.getCourseRun().getId().equals(run.getId()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));

        String username = enrollment.getUser().getUsername();
        courseRunEnrollmentRepository.delete(enrollment);

        redirectAttributes.addFlashAttribute("successMessage",
                "Removed " + username + " from " + run.getTitle() + ".");
        return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/enrollments";
    }

    // =========================================================================
    // Test date creation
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

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationCounts", registrationCounts);
        model.addAttribute("instructorRuns", instructorRuns);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/course_run_testdates";
    }

    @GetMapping("/courseruns/{id}/testdates/create")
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

        List<CourseRun> instructorRuns = courseRunRepository.findActiveRunsByInstructor(course, user);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("instructorRuns", instructorRuns);
        model.addAttribute("activeRunId", run.getId());
        model.addAttribute("currentUser", user);
        return "courses/create_test_dates";
    }

    @PostMapping("/courseruns/{id}/testdates/create")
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
                        redirectAttributes.addFlashAttribute("errorMessage",
                                "Invalid score for " + reg.getUser().getDisplayName() + ": must be between 0 and 100.");
                    } else {
                        result.setPercentage(value);
                    }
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
        return "redirect:/courses/" + slug + "/instructor/test-dates/" + id + "/results";
    }
}
