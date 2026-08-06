"""Targeted fixes for test status calculation per spec."""


# Fix 1: In _calculate_test_status function - change the FAILED return to honor attendance
old_code_part = '''            result.passes if not attended'''  
new_fixed_lines_around_is_passed_checking_failed_result = """            
        # Check pass/fail after evaluating result.exists() 
        # Requirement 6 is that failed count only counts tests where student ATTENDED and graded:fail        
if result and hasattr(result, 'passed') and reg.result.passed == True"""