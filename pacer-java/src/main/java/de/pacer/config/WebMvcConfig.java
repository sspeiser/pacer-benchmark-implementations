package de.pacer.config;

import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.PathMatchConfigurer;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.web.util.pattern.PathPatternParser;

@Configuration
public class WebMvcConfig implements WebMvcConfigurer {

    private final PrivacyConsentInterceptor privacyConsentInterceptor;
    private final InstructorRunMenuInterceptor instructorRunMenuInterceptor;

    public WebMvcConfig(PrivacyConsentInterceptor privacyConsentInterceptor,
                        InstructorRunMenuInterceptor instructorRunMenuInterceptor) {
        this.privacyConsentInterceptor = privacyConsentInterceptor;
        this.instructorRunMenuInterceptor = instructorRunMenuInterceptor;
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(privacyConsentInterceptor);
        registry.addInterceptor(instructorRunMenuInterceptor);
    }

    // Spring 6's PathPatternParser stopped matching an optional trailing slash by
    // default (CVE-2021-22119-driven change). All Pacer e2e tests navigate with a
    // trailing slash (matching Django's URL convention), so without this every
    // "GET /courses/{slug}/units" mapping 404s on "/courses/{slug}/units/".
    @Override
    public void configurePathMatch(PathMatchConfigurer configurer) {
        PathPatternParser parser = new PathPatternParser();
        parser.setMatchOptionalTrailingSeparator(true);
        configurer.setPatternParser(parser);
    }
}
