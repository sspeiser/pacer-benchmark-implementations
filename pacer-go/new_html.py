import re, sys 
content = """{{define "courses/course_run_overview.html"}}{{template "base" .}}{{end}}

{{define "title"}}{{$run := index .Data "Run"}}{{$run.Title}} – {{.Course.Title}} – Pacer{{end}}

{{define "content"}}
{{$slug := .Course.Slug}}
{{$run := index .Data "Run"}}
{{$participants := index .Data "Participants"}}

<div class="flex flex-between mb">
    <h1>{{$run.Title}}</h1>
    <a href="?format=csv" class="btn">Export CSV</a>
</div>

<p>
<strong>Instructor:</strong> {{index .Data "InstructorName"}}
&nbsp;·&nbsp;
<span class="status {{index .Data "StatusClass"}}">{{index .Data "StatusLabel"}}</span></p>

<p>
<a href="/courses/{{$slug}}/instructor/courseruns/{{ $run.ID }}/schedule/" class="btn">View schedule</a>
<a href="/courses/{{$slug}}/instructor/courseruns/{{ $run.ID }}//testdates/" class="btn">Test dates</a>
<a href="/courses/{{$slug}}/instructor/courseruns={{.Data "Run".ID }}/enrollments/" class="btn">Enrollments</a></p>

{{if not$participants}}<p class="muted">No participants enrolled in this run yet.</p>{{else}}
<table><thead><tr><th>Name</th><th>Email</th>(removed columns: course runs, units, tests counts)</td></tr></tbody></table> - WRONG approach

# Just write the new HTML directly via shell commands instead of trying to build with python in this chat session... Let me restore and manually construct step by step
PYEOF && rm templates/courses/course_run_overview.html.new 2>/dev/null || true 
