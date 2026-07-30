package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.*;
import de.pacer.service.CourseRunService;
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
import java.time.format.DateTimeParseException;
import java.util.*;

@Controller
@RequestMapping("/courses/{slug}/instructor/courseruns")
public class CourseRunController {

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseRunRepository courseRunRepository;
    private final CourseRunService courseRunService;
    private final UserRepository userRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final CourseRunEnrollmentRepository enrollmentRepository;

    public CourseRunController(CourseRepository courseRepository,
                                CourseUserRepository courseUserRepository,
                                CourseRunRepository courseRunRepository,
                                CourseRunService courseRunService,
                                UserRepository userRepository,
                                TestDateRepository testDateRepository,
                                TestRegistrationRepository testRegistrationRepository,
                                TestResultRepository testResultRepository,
                                CourseRunEnrollmentRepository enrollmentRepository) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.courseRunRepository = courseRunRepository;
        this.courseRunService = courseRunService;
        this.userRepository = userRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.enrollmentRepository = enrollmentRepository;
    }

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

    @GetMapping("")
    public String listRuns(@PathVariable String slug,
                           @RequestParam(required = false) String status,
                           @RequestParam(required = false) String scope,
                           @AuthenticationPrincipal UserDetails principal,
                           Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        List<CourseRun> runs = courseRunService.listRuns(course, user, status, scope);
        Map<Long, Long> enrollmentCounts = new HashMap<>();
        Map<Long, Integer> testDateCounts = new HashMap<>();

        for (CourseRun run : runs) {
            enrollmentCounts.put(run.getId(), (long) enrollmentRepository.countByCourseRun(run));
            testDateCounts.put(run.getId(), testDateRepository.findByCourseRunOrderByScheduledAt(run).size());
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("runs", runs);
        model.addAttribute("enrollmentCounts", enrollmentCounts);
        model.addAttribute("testDateCounts", testDateCounts);
        model.addAttribute("currentUser", user);
        return "courses/manage_course_runs";
    }

    @GetMapping("/new")
    public String createForm(@PathVariable String slug,
                             @AuthenticationPrincipal UserDetails principal,
                             Model model) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("instructorCandidates", courseRunService.getInstructorCandidates(course));
        model.addAttribute("currentUser", user);
        model.addAttribute("run", new CourseRun());
        return "courses/create_course_run";
    }

    @PostMapping("")
    public String create(@PathVariable String slug,
                         @RequestParam Map<String, String> params,
                         @AuthenticationPrincipal UserDetails principal,
                         RedirectAttributes ra) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        try {
            CourseRun run = new CourseRun();
            run.setTitle(params.get("title"));
            run.setSemester(params.get("semester"));
            run.setStudyProgram(params.get("study_program"));
            run.setCourseLevel(params.get("course_level"));
            String statusStr = params.get("status");
            if (statusStr != null) {
                run.setStatus(CourseRunStatus.valueOf(statusStr.toUpperCase()));
            } else {
                run.setStatus(CourseRunStatus.ACTIVE);
            }
            run.setStartDate(LocalDate.parse(params.get("start_date")));
            run.setEndDate(LocalDate.parse(params.get("end_date")));
            run.setWeeks(Integer.parseInt(params.get("weeks")));
            run.setExcludedWeeks(params.get("excluded_weeks"));
            run.setTestDateCount(Integer.parseInt(params.get("test_date_count")));

            String instructorIdStr = params.get("instructor");
            if (instructorIdStr != null && !instructorIdStr.isBlank()) {
                try {
                    User instructor = userRepository.findById(Long.parseLong(instructorIdStr)).orElse(null);
                    run.setInstructor(instructor);
                } catch (NumberFormatException e) {
                    throw new IllegalArgumentException("Invalid instructor ID.");
                }
            }

            courseRunService.createRun(course, run);
            ra.addFlashAttribute("successMessage", "Course run created.");
        } catch (IllegalArgumentException | DateTimeParseException e) {
            ra.addFlashAttribute("error", e.getMessage());
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        } catch (Exception e) {
            ra.addFlashAttribute("error", "An unexpected error occurred.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/new";
        }

        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping("/{id}/edit")
    public String editForm(@PathVariable String slug,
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
        model.addAttribute("instructorCandidates", courseRunService.getInstructorCandidates(course));
        model.addAttribute("currentUser", user);
        return "courses/edit_course_run";
    }

    @PostMapping("/{id}/edit")
    public String update(@PathVariable String slug,
                         @PathVariable Long id,
                         @RequestParam Map<String, String> params,
                         @AuthenticationPrincipal UserDetails principal,
                         RedirectAttributes ra) {
        User user = resolveUser(principal);
        Course course = resolveCourse(slug);
        CourseContext ctx = buildContext(user, course);
        requireInstructor(ctx);

        try {
            CourseRun updates = new CourseRun();
            updates.setTitle(params.get("title"));
            updates.setSemester(params.get("semester"));
            updates.setStudyProgram(params.get("study_program"));
            updates.setCourseLevel(params.get("course_level"));
            String statusStr = params.get("status");
            if (statusStr != null) {
                updates.setStatus(CourseRunStatus.valueOf(statusStr.toUpperCase()));
            } else {
                updates.setStatus(CourseRunStatus.ACTIVE);
            }
            updates.setStartDate(LocalDate.parse(params.get("start_date")));
            updates.setEndDate(LocalDate.parse(params.get("end_date")));
            updates.setWeeks(Integer.parseInt(params.get("weeks")));
            updates.setExcludedWeeks(params.get("excluded_weeks"));
            updates.setTestDateCount(Integer.parseInt(params.get("test_date_count")));

            String instructorIdStr = params.get("instructor");
            if (instructorIdStr != null && !instructorIdStr.isBlank()) {
                try {
                    User instructor = userRepository.findById(Long.parseLong(instructorIdStr)).orElse(null);
                    updates.setInstructor(instructor);
                } catch (NumberFormatException e) {
                    throw new IllegalArgumentException("Invalid instructor ID.");
                }
            } else {
                updates.setInstructor(null);
            }

            courseRunService.updateRun(id, updates);
            ra.addFlashAttribute("successMessage", "Course run updated.");
        } catch (IllegalArgumentException | DateTimeParseException e) {
            ra.addFlashAttribute("error", e.getMessage());
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
        } catch (Exception e) {
            ra.addFlashAttribute("error", "An unexpected error occurred.");
            return "redirect:/courses/" + slug + "/instructor/courseruns/" + id + "/edit";
        }

        return "redirect:/courses/" + slug + "/instructor/courseruns";
    }

    @GetMapping("/{id}/create-test-dates")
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

    @PostMapping("/{id}/create-test-dates")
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

        List<TestDate> created = new ArrayList<>();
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
        return "redirect:/courseruns/" + id + "/testdates";
    }
}
