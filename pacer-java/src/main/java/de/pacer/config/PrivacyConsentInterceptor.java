package de.pacer.config;

import de.pacer.domain.User;
import de.pacer.repository.PrivacyConsentRepository;
import de.pacer.repository.UserRepository;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.HandlerInterceptor;

@Component
public class PrivacyConsentInterceptor implements HandlerInterceptor {

    private final PrivacyConsentRepository privacyConsentRepository;
    private final UserRepository userRepository;

    public PrivacyConsentInterceptor(PrivacyConsentRepository privacyConsentRepository,
                                     UserRepository userRepository) {
        this.privacyConsentRepository = privacyConsentRepository;
        this.userRepository = userRepository;
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) throws Exception {
        String path = request.getRequestURI();

        // Exempt paths
        if (path.startsWith("/accounts/")
                || path.equals("/logout")
                || path.startsWith("/legal/")
                || path.startsWith("/css/")
                || path.startsWith("/js/")
                || path.startsWith("/static/")) {
            return true;
        }

        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null || !auth.isAuthenticated() || auth.getPrincipal().equals("anonymousUser")) {
            return true;
        }

        String email = auth.getName();
        User user = userRepository.findByEmail(email).orElse(null);
        if (user == null) return true;

        if (!privacyConsentRepository.existsByUser(user)) {
            HttpSession session = request.getSession();
            session.setAttribute("consentRedirectUrl", path);
            response.sendRedirect("/legal/privacy");
            return false;
        }

        return true;
    }
}
