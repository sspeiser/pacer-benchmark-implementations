package de.pacer.controller;

import de.pacer.domain.*;
import de.pacer.repository.CourseRepository;
import de.pacer.service.ProgressService;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.stereotype.Controller;
import org.springframework.validation.BindingResult;
import org.springframework.web.bind.WebDataBinder;
import org.springframework.web.bind.annotation.*;

import java.io.PrintWriter;
import java.time.LocalDate;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Controller for course run management (instructor-facing).
 */
@Controller
@RequestMapping("/courses/{slug}/instructor")
public class CourseRunController {

    private final ProgressService progressService;
    private final UserRepository userRepository;

    @Autowired(required = false)
    public CourseRunController(ProgressService progressService, UserRepository userRepository) {}


}