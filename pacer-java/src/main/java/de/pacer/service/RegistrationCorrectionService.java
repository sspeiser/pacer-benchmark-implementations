package de.pacer.service;

import de.pacer.domain.*;
import de.pacer.repository.CourseRunEnrollmentRepository;
import org.springframework.stereotype.Service;
import com.fasterxml.jackson.core.JsonProcessingException;

@Service
public class RegistrationCorrectionService {

    private final TestDateRepository testDateRepository;
    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private CourseRunEnrollmentRepository courseRunEnrollmentRepository = null;  // TODO: wire properly after fixing
    
}
