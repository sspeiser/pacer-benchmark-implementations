package de.pacer.domain;

import jakarta.persistence.*;

@Entity
@Table(name = "materials")
public class Material {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "unit_id", nullable = false)
    private Unit unit;

    @Column(nullable = false)
    private String title;

    @Column
    private String link;

    @Column
    private String category;

    // REQUIRED / OPTIONAL (stored uppercase)
    @Column(name = "material_type")
    private String materialType;

    // VIDEO / BOOK / TEXT / ARTICLE / EXERCISE / QUIZ / WORKBOOK / OTHER (stored uppercase)
    @Column(name = "skill_level")
    private String skillLevel;

    // BASIC / INTERMEDIATE / EXPERT (stored uppercase)
    @Column(name = "display_order")
    private int displayOrder = 0;

    public Material() {}

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public Unit getUnit() { return unit; }
    public void setUnit(Unit unit) { this.unit = unit; }

    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }

    public String getLink() { return link; }
    public void setLink(String link) { this.link = link; }

    public String getCategory() { return category; }
    public void setCategory(String category) { this.category = category; }

    public String getMaterialType() { return materialType; }
    public void setMaterialType(String materialType) { this.materialType = materialType; }

    public String getSkillLevel() { return skillLevel; }
    public void setSkillLevel(String skillLevel) { this.skillLevel = skillLevel; }

    public int getDisplayOrder() { return displayOrder; }
    public void setDisplayOrder(int displayOrder) { this.displayOrder = displayOrder; }
}
