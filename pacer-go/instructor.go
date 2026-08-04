

// StudentDetail handler - read-only detail page for participant over whole course history displaying enrolled runs list showing title dates status sequence per run plus unit progress table rows distinguishing finished vs in-progress units as R5 spec requires and test registrations with attendance yes/no bool percentage passed fail notes awaiting result matching acceptance criteria.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
