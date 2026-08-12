package de.pacer.config;

import jakarta.servlet.Filter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;
import java.util.Map;

@Component
public class RequestLogFilter implements Filter {
    @Override
    public void doFilter(ServletRequest request, ServletResponse response, FilterChain chain)
            throws IOException, ServletException {
        HttpServletRequest req = (HttpServletRequest) request;
        if ("POST".equalsIgnoreCase(req.getMethod()) || req.getRequestURI().contains("results")) {
            StringBuilder sb = new StringBuilder();
            sb.append(System.currentTimeMillis()).append(" ").append(req.getMethod())
              .append(" ").append(req.getRequestURI());
            if ("POST".equalsIgnoreCase(req.getMethod())) {
                sb.append(" params=");
                Map<String, String[]> params = req.getParameterMap();
                boolean first = true;
                for (Map.Entry<String, String[]> e : params.entrySet()) {
                    if (!first) sb.append("&");
                    first = false;
                    sb.append(e.getKey()).append("=").append(String.join(",", e.getValue()));
                }
            }
            sb.append("\n");
            try {
                Files.write(Paths.get("pacer_req_trace.log"), sb.toString().getBytes(),
                        StandardOpenOption.CREATE, StandardOpenOption.APPEND);
            } catch (Exception ignored) {}
        }
        chain.doFilter(request, response);
    }
}
