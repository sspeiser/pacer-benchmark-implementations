package de.pacer.controller;

import de.pacer.domain.PrivacyConsent;
import de.pacer.domain.User;
import de.pacer.repository.PrivacyConsentRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.time.LocalDateTime;

@Controller
@RequestMapping("/legal")
public class LegalController {

    private final PrivacyConsentRepository privacyConsentRepository;
    private final UserRepository userRepository;

    public LegalController(PrivacyConsentRepository privacyConsentRepository,
                           UserRepository userRepository) {
        this.privacyConsentRepository = privacyConsentRepository;
        this.userRepository = userRepository;
    }

    @GetMapping("/privacy")
    public String privacy() {
        return "legal/privacy";
    }

    @GetMapping("/impressum")
    public String impressum() {
        return "legal/impressum";
    }

    @PostMapping("/consent")
    public String consent(@AuthenticationPrincipal UserDetails principal,
                          HttpServletRequest request,
                          HttpSession session,
                          RedirectAttributes redirectAttributes) {
        if (principal != null) {
            User user = userRepository.findByEmail(principal.getUsername()).orElse(null);
            if (user != null) {
                PrivacyConsent consent = privacyConsentRepository.findByUser(user)
                        .orElse(new PrivacyConsent());
                consent.setUser(user);
                consent.setConsentGivenAt(LocalDateTime.now());
                consent.setPolicyVersion("1.0");
                consent.setIpAddress(request.getRemoteAddr());
                privacyConsentRepository.save(consent);
            }
        }

        String redirectUrl = (String) session.getAttribute("consentRedirectUrl");
        session.removeAttribute("consentRedirectUrl");
        if (redirectUrl != null && !redirectUrl.isEmpty()) {
            return "redirect:" + redirectUrl;
        }
        return "redirect:/courses/";
    }
}
