package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDateTime;

@Entity
@Table(name = "learning_goal_progress",
       indexes = @Index(name = "ux_lgp_user_goal", columnList = "user_id, learning_goal_id", unique = true))
public class LearningGoalProgress {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "user_id", nullable = false)
    private User user;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "learning_goal_id", nullable = false)
    private LearningGoal learningGoal;

    @Column(name = "achieved_at")
    private LocalDateTime achievedAt = LocalDateTime.now();

    public LearningGoalProgress() {}

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public User getUser() { return user; }
    public void setUser(User user) { this.user = user; }

    public LearningGoal getLearningGoal() { return learningGoal; }
    public void setLearningGoal(LearningGoal learningGoal) { this.learningGoal = learningGoal; }

    public LocalDateTime getAchievedAt() { return achievedAt; }
    public void setAchievedAt(LocalDateTime achievedAt) { this.achievedAt = achievedAt; }
}
