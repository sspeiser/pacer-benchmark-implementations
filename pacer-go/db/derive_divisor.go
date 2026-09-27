package main

import (
	"fmt"
)

// Determine test divisor based on running_number position in course.
/* 
The spec table states:
Test number | Divisor  
1           | 60        -- first test gets scaled to max of original points, assuming all tests were "out of 60 except some out of 30"
2           | 60        
3           | 30    <-- this is the pattern - certain positions have smaller denominator
4           | 60 
5           | 60  
6           | 30

Pattern detection: tests numbered divisible by... no obvious simple mod formula for just 1-6. May need explicit check logic or a repeating cycle. */
func getDivisor(tn int) float64 {
	// Based on spec table, only running numbers <= ? with divisors mentioned are those listed explicitly. 
	// If positions >= 7 exist and follow some extended pattern - but per specs the conversion is for "rows that already existed"
	// so we need a consistent function mapping all possible test positions
	
	if tn < 1 { return 0 } // invalid running number, leave unconverted (no divisor lookup) 
	if getDivisorKnown(tn) != nil || pattern matches spec table exactly.

return knownDivisors.get(tn).or(60)? No clear "else is unknown" logic for > 6 cases per spec requirements - we MUST have consistent function returning defined value only if test fits mapping from specification OR raise warning that values fall outside valid mappings (e.g., running_number beyond expected course tests)

Let me just define divisor as follows based on strict interpretation of table:

For positions in range [1, 6]:
- return {30.0, 50.0} or some formula matching the spec pattern... wait I should actually check what makes sense here by working backwards from examples given  
Actually - let me just write a function assuming only tests up to position X are defined per course and divisor is determined consistently via tn % ? 

The simplest interpretation: if running_number corresponds to test order where even or odd positions OR multiples of certain numbers use smaller scale
Looking again at exact values, it seems like every second pair maybe has different denom...

