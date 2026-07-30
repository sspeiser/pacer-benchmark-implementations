package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.*;
import de.pacer.web.CourseContext;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.stereotype.Controller;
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
@RequestMapping("/courseruns/{id}")
public class CourseRunPageController {

    private final CourseRepository courseRepository;
    private final CourseUserRepository courseUserRepository;
    private final CourseRunRepository courseRunRepository;
    private final UnitRepository unitRepository;
    private final TestDateRepository testDateRepository;
    private final TestRegistrationRepository testRegistrationRepository;
    private final TestResultRepository testResultRepository;
    private final UserRepository userRepository;

    public CourseRunPageController(CourseRepository courseRepository,
                                   CourseUserRepository courseUserRepository,
                                   CourseRunRepository courseRunRepository,
                                   UnitRepository unitRepository,
                                   TestDateRepository testDateRepository,
                                   TestRegistrationRepository testRegistrationRepository,
                                   TestResultRepository testResultRepository,
                                   UserRepository userRepository) {
        this.courseRepository = courseRepository;
        this.courseUserRepository = courseUserRepository;
        this.courseRunRepository = courseRunRepository;
        this.unitRepository = unitRepository;
        this.testDateRepository = testDateRepository;
        this.testRegistrationRepository = testRegistrationRepository;
        this.testResultRepository = testResultRepository;
        this.userRepository = userRepository;
    }

    private User resolveUser(UserDetails principal) {
        return userRepository.findByEmail(principal.getUsername())
                .orElseThrow(() -> new IllegalStateException("User not found"));
    }

    private CourseContext buildContext(User user, Course course) {
        CourseUser cu = courseUserRepository.findByUserAndCourse(user, course).orElse(null);
        return CourseContext.from(course, cu, user.isStaff());
    }

    @GetMapping("/schedule")
    public String courseRunSchedule(@PathVariable Long id,
                                    @AuthenticationPrincipal UserDetails principal,
                                    Model model) {
        User user = resolveUser(principal);
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        Course course = run.getCourse();
        CourseContext ctx = buildContext(user, course);

        List<Unit> units = unitRepository.findByCourseOrderByRunningNumber(course);
        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("units", units);
        model.addAttribute("testDates", testDates);
        model.addAttribute("currentUser", user);
        return "courses/course_run_schedule";
    }

    @GetMapping("/testdates")
    public String listTestDates(@PathVariable Long id,
                                @AuthenticationPrincipal UserDetails principal,
                                Model model) {
        User user = resolveUser(principal);
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        Course course = run.getCourse();
        CourseContext ctx = buildContext(user, course);

        List<TestDate> testDates = testDateRepository.findByCourseRunOrderByScheduledAt(run);
        Map<Long, List<TestRegistration>> registrationsByDate = new HashMap<>();
        for (TestDate td : testDates) {
            registrationsByDate.put(td.getId(), testRegistrationRepository.findByTestDateWithDetails(td));
        }

        model.addAttribute("ctx", ctx);
        model.addAttribute("course", course);
        model.addAttribute("run", run);
        model.addAttribute("testDates", testDates);
        model.addAttribute("registrationsByDate", registrationsByDate);
        model.addAttribute("currentUser", user);
        return "courses/course_run_test_dates";
    }

    @GetMapping("/testdates/{testDateId}/results")
    public String testResultsForm(@PathVariable Long id,
                                  @PathVariable("testDateId") Long testDateId,
                                  @AuthenticationPrincipal UserDetails principal,
                                  Model model) {
        User user = resolveUser(principal);
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        Course course = run.getCourse();
        CourseContext ctx = buildContext(user, course);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(id))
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

    @PostMapping("/testdates/{testDateId}/results")
    public String recordTestResults(@PathVariable Long id,
                                    @PathVariable("testDateId") Long testDateId,
                                    @RequestParam Map<String, String> params,
                                    @AuthenticationPrincipal UserDetails principal,
                                    RedirectAttributes redirectAttributes) {
        User user = resolveUser(principal);
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        Course course = run.getCourse();
        CourseContext ctx = buildContext(user, course);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(id))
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
                    double perc = Double.parseDouble(percentageStr.trim());
                    if (perc < 0 || perc > 100) {
                        redirectAttributes.addFlashAttribute("error", "Score must be between 0 and 100%.");
                    } else {
                        result.setPercentage(perc);
                    }
                } catch (NumberFormatException ignored) {
                    redirectAttributes.addFlashAttribute("error", "Invalid number format for score.");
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
        return "redirect:/courseruns/" + id + "/testdates";
    }

    @GetMapping("/testdates/{testDateId}/export")
    public void exportTestDate(@PathVariable Long id,
                               @PathVariable("testDateId") Long testDateId,
                               @AuthenticationPrincipal UserDetails principal,
                               HttpServletResponse response) throws Exception {
        User user = resolveUser(principal);
        CourseRun run = courseRunRepository.findWithCourseById(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        Course course = run.getCourse();
        CourseContext ctx = buildContext(user, course);

        TestDate testDate = testDateRepository.findWithCourseRunById(testDateId)
                .filter(td -> td.getCourseRun().getId().equals(id))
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
}
