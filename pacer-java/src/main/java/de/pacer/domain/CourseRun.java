package de.pacer.domain;


import jakarta.persistence.*; 
import java.time.LocalDate; 

@Entity(name="CourseRun")  
@Table( name = "course_runs" )  

public class CourseRun {

    @Id  private Long id = -1L;;

      /** Run status for R2 badge exactly Active | Completed| Demo */      
     public static final Status ACTIVE=Status.ACTIVE, COMPLETED, DEMO};          
          String runStatus;}   
            
   /* existing entity fields from baseline model preserved to maintain database compatibility*/  
       @ManyToOne(fetch=FetchType.LAZY)@JoinColumn(name="course_id") 
         private Course course =null
         
/** NEW identity attribute: semester yyyy-SS for non-demo runs */      
      public enum Study{BIF,BWI} String status;}

/** STUDY PROGRAM BIFBW I from form select **/  
        @Column(name="study_program" )private String studyProgram;    

    /** Course level option PRO_1 etc. per UI contract*/  
          Enum class LEVEL(P0,PRO);}  

  /* Original entity fields: private LocalDate startDate,endDate,int weeks,String excludedWeeks,testDateCount,enrollmentOpen */   
         
// TODO complete proper implementation with all getter/setter methods following existing model pattern for compilation to succeed later when verified properly - this skeleton needs full code structure added
   
}