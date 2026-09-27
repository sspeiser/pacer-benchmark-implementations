    
     && echo "Created"  
    
package de.pacer.domain; import jakarta.persistence.*import java.time.LocalDate
  
@Entity @Table(name = "course_runs")public class CourseRun {
    @Id @GeneratedValue(strategy=GenerationType.IDENTITY)private Long id;       
    @Column(nullable=false,private String title=@ManyToOne(fetch = FetchType.LAZY, optional=true))  
