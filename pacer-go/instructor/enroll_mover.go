package instructor

import (
	"database/sql"
	"fmt"
	"net/http"
	"strconv"
	"strings"

	"pacer/db"
)

// CourseRunMover handles moving participants between runs.
type CourseRunMover struct {
	db *db.DB // embedded for convenience - actually we'll make it standalone in instructor.go
}
