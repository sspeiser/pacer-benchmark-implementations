package de.pacer.service;

import de.pacer.domain.ActivityLog;
import de.pacer.domain.Course;
import de.pacer.domain.User;
import de.pacer.repository.ActivityLogRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class ActivityService {

    // Activity type constants
    public static final String UNIT_START = "UNIT_START";
    public static final String UNIT_FINISH = "UNIT_FINISH";
    public static final String LEARNING_GOAL_COMPLETE = "LEARNING_GOAL_COMPLETE";
    public static final String MATERIAL_CLICK = "MATERIAL_CLICK";
    public static final String TEST_REGISTER = "TEST_REGISTER";
    public static final String TEST_UNREGISTER = "TEST_UNREGISTER";

    private final ActivityLogRepository activityLogRepository;

    public ActivityService(ActivityLogRepository activityLogRepository) {
        this.activityLogRepository = activityLogRepository;
    }

    @Transactional
    public void log(User user, Course course, String activityType, String entityType, Long entityId) {
        log(user, course, activityType, entityType, entityId, "{}");
    }

    @Transactional
    public void log(User user, Course course, String activityType, String entityType, Long entityId, String metadata) {
        ActivityLog entry = new ActivityLog();
        entry.setUser(user);
        entry.setCourse(course);
        entry.setActivityType(activityType);
        entry.setEntityType(entityType);
        entry.setEntityId(entityId);
        entry.setMetadata(metadata != null ? metadata : "{}");
        activityLogRepository.save(entry);
    }
}
