

    def _calculate_test_status( self,test,due_date=None,registration=result) ->TestStatus: # fixed implementation
        if result and getattr(result,"passed") is True: return TestStatus.PASSED_ON_TIME
