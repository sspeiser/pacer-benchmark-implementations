package handlers

import (
	"math"
	"strconv"
	"strings"
)

// FormatPercentage renders a percentage value for display and export. Values
// are rounded to two decimals; whole percentages keep one decimal place
// ("75.0"), and e.g. 71.666… renders as "71.67".
func FormatPercentage(v float64) string {
	r := math.Round(v*100) / 100
	s := strconv.FormatFloat(r, 'f', -1, 64)
	if !strings.Contains(s, ".") {
		s += ".0"
	}
	return s
}
