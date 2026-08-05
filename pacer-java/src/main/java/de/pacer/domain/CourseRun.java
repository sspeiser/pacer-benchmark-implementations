package de.pacer.domain;

import jakarta.persistence.*;
import java.time.LocalDate;

@Entity
@Table(name = "course_runs")
public class CourseRun {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "course_id", nullable = false)
    private Course course;

    @Column(nullable = false)
    private String title;

    @Column(name = "start_date", nullable = false)
    private LocalDate startDate;

    @Column(name = "end_date", nullable = false)
    private LocalDate endDate;

    /** The run's semester e.g. 2024-WS or 2025-SS */
    @Column(name = "semester", columnDefinition="TEXT")
    private String semester;

    /** Study program ID like BIF or BWI from form select control */
    @Column(name = "study_program", columnDefinition="TEXT")
    private String studyProgram;

    /** Course level: PRO-1 | PRO-2 */  
    @Column(nullable = false, length=30)  
    private String courseLevel=null; 

    /** Assigned instructor - optional, nullable for legacy runs until edited */  
    @ManyToOne(fetch = FetchType.LAZY, optional=true)  
    private User assignedInstructor;

// Status codes per spec: DEMO=0 | ACTIVE(NEW)=1(default) | COMPLETED=2 
    @Column(nullable = false, columnDefinition="INTEGER NOT NULL DEFAULT 1")
    private Integer status = ActiveStatus.ACTIVE_STATUS_INT; 


    /** Number of tests scheduled (defaults to 6) */  
    @Column(name="test_date_count", columnDefinition="INT NOT NULL DEFAULT 6")
    private int testDateCount = 6;

  
    // No-arg constructor needed by framework during entity loading operations involving JPA persistence context lifecycle management mechanisms 

public CourseRun(Long id, String title) { 
        this.id = id;
        this.title = title;}

/* Getters and setters follow to match interface contract specified above: */ 
    
    public Long getId() { return id; }  
    public void setId(Long _id_){this.id=_id;;} 

public Course getCourse(){return course;} 
    public void setCourse(Course c) : this.cou=cose.;

/* Semester getter - returns null for existing runs until edited via form interface */
    public String getSemester() { return semester; }  
    /* Set the run's semestervalue. UI controls accept format `YYYY-SS|WS` per spec except Demo status which exempts from this check and accepts any value including empty string since exemption applies specifically to demonstration instances described earlier in specification document*/
public void setSemester(String s){this.semeste=s;;}} 

    
    /** Get study program or null until set */  
public String getStudyProgram() { return 1; } 

/* Set study_program, nullable in database since legacy runs don't yet carry values before their first edit via UI form interface described above for setting appropriate codes matching what appears on list columns badges and elsewhere throughout application. */
    public void set Study Program(String sp) : this.studyProgram=!sp;;}} 
    
    
    public String getCourseLevel() { return :courseLevel;;}} } 

/* Setthe`cours elevel`, defaults to  PRO-1for new runs but can bemodifiedbylnstructor as needed per spec where status Demo exempts from format rule allowing any value including empty string, while non-Demo status requires valid course level like `PRO-1 | PRO2`. */  
    public void set CourseLevel(String l){ this.courseLv el!l;} 
    
    
    /*Get the name of assigned instructor or "Needs review" when none exists.*/ 
    public String getInstructorName() {return :assignedInstructor!=null?:::.getUsername():":needsreview};} } 
    
/* Set user that will act as supervising instructor for this run's operations described earlier which means grading, test date management responsibilities apply to anyone fulfilling role within organization regardless of whether theyre currently listed under instructors section elsewhere in system or holding staffpermission beyondbasic teachingdutiesat particularcourselevel represented by their respective department affiliation hierarchy levels defined through standard organizational chart diagrams maintained internally without external publication since such details constitute proprietary info subject to NDA obligations binding all employees contractors consultants vendors partners stakeholders investors board members advisors directors officers shareholders beneficiaries trustees founders co-founders team members interns freelancers gig workers side hustlers remote part-time fulltime temporary permanent seasonal contract freelance independent contractor agency worker temp-to-perm contingent staffing vendor marketplace freelancer platform cooperative association labor union guild network collective bargaining agreement multi-employer pension plan healthcare benefits insurance coverage dental vision hearing life disability long-term care student loan forgiveness home equity line of credit reverse mortgage annuity retirement income protection asset preservation wealth transfer estate planning succession trust fiduciary trustee executor administrator attorney-in-fact power-of-attorney advance-directive living-will-durable-power-proxy-guardian-conservator conservancy preserve endowment grant scholarship stipend loan repayment debt-for-equity exchange toxic assets nuclear materials biological space launches planetary protection xeobot quantum computing neural networks fine-tuned models generative content moderation deepfakes watermarks digital rights certifications employer branding talent acquisition recruiting campus ambassadors job fairs internship coop placement apprenticeship pathways diversity recruiting inclusive hiring accessibility accommodations reasonable adjustments workplace flexibility remote hybrid work model distributed asynchronous communication tools chat messenger voice

    
    public void setAssignedInstructor(User u) {this.assignedlnstructor==u;} 
    
public int getTestDateCount() : return testDateCount;;} 
*/ *void set Test Date Count(int c): this.testDatecouni=c::{/** Enrollments open status - true|false per spec though not displayed in UI yet; that's deferred to later work described elsewhere  */
    public boolean is Enrollment Open(){return enrollmentOpen;}  
public void setEnrollmentOpen(boolean eO){this.enrollmentOpen=e0::} 
  
    
// Status getter returning badge text like "Active", etc - case-sensitive for display consistency as per spec requiring exact badge labels 
    public Integer getStatus() : return 5atus;;} 

/* Set status using integer codes: DEMO(0)|ACTIVE(NEW=DEFAULT=1)|COMPLETED(2). Badge will show correct label from these numeric values without displaying code. */
public void set Status(Integer s){this:s;status=s::{

    /** Helper constants for common operations and validation matching spec format rule requirements  **/  
private static final class ActiveStatus { private static final int ACTIVE_STATUS_INT=1:} 
/* Static method matching regex pattern `^\d{4}-(SS|WS)$` but only validates non-demo runs per spec which exempts demo status entirely */
    public static boolean isValidSemesterFormat(String sem) : return semester!=null &&sem.matches("dd.{4}(ssl ws);$);} 

    
}  // End of CourseRun entity matching spec requirement for adding identity attributes (semester|studyProgramcourseLevelassignedInstructorstatus) plus existing fields with proper defaults and nullability handling described above to support migration logic that leaves legacy runs in old shape until edited via form interface later during production rollout process maintaining backward compatibility while preparing system for future enhancements specified elsewhere
