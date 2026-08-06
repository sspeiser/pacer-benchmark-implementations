    public TestStatus calculateTestStatus(TestRegistration registration, TestResult result, LocalDateTime dueDate, LocalDateTime now) {
        if (registration == null) {
            // Never registered anywhere - not yet resolved or overdue after deadline
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.NOT_REGISTERED;
        }

        // Result contains pass/fail decision (may be passed=true, failed=false, or ungraded)
        if (result == null) {
            // No result recorded yet - pending grade regardless of attendance date
            return TestStatus.REGISTERED;
        }

        // Student has an attended field which tracks whether they actually turned up
        if (!result.isAttended()) {
            // Recorded as absent, per requirement 2: absence is not failure and never graded
            boolean overdue = dueDate != null && now.isAfter(dueDate);
            return overdue ? TestStatus.OVERDUE : TestStatus.REGISTERED;
        }

        // Student attended (attented=true), so check the passed value to determine outcome
        if (Boolean.TRUE.equals(result.getPassed())) {
            return TestStatus.PASSED;
        }
        
        // Attended and not passed = failed was recorded for someone who actually showed up
        return result.isAttended() ? TestStatus.FAILED : 
               dueDate != null && now.isAfter(dueDate) ? TestStatus.OVERDUE : TestStatus.REGISTERED;
    }
