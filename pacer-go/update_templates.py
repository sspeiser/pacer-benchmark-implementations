import sys

# Update course_run_overview.html
with open('templates/courses/course_run_overview.html', 'r') as f:
    content_ov = f.read()

old_ov = """	<thead>
		<tr>
			<th>Name</th>
			<th>Email</th>
			<th>Units</th>
			<th>Tests</th>
			<th>Failed</th>
			<th>Next unit</th>
			<th>Next test</th>
			<th>Status</th>
		</tr>
	</thead>
	<tbody>
	{{range $participants}}
	<tr>
		<td>{{.User.FirstName}} {{.User.LastName}}</td>
		<td>{{.User.Email}}</td>
		<td>{{.UnitsDone}} / {{.TotalUnits}}</td>
		<td>{{.TestsDone}} / {{.TotalTests}}</td>
		<td>{{.Failed}}</td>
		<td>{{if .NextUnit}}{{.NextUnit}}{{else}}—{{end}}</td>
		<td>{{if .NextTest}}{{.NextTest}}{{else}}—{{end}}</td>
		<td><span class="status {{.StatusClass}}">{{.StatusLabel}}</span></td>
	</tr>
	{{end}}
	</tbody>"""

new_ov = """	<thead>
		<tr>
			<th>Name</th>
			<th>Course runs</th>
			<th>Email</th>
			<th>Units</th>
			<th>Tests</th>
			<th>Failed</th>
			<th>Next unit</th>
			<th>Next test</th>
			<th>Status</th>
		</tr>
	</thead>
	<tbody>
	{{range $participants}}
	<tr>
		<td>{{.User.FirstName}} {{.User.LastName}}</td>
		<td>{{.RunCount}}</td>
		<td>{{.User.Email}}</td>
		<td>{{.UnitsDone}} / {{.TotalUnits}}</td>
		<td>{{.TestsDone}} / {{.TotalTests}}</td>
		<td>{{.Failed}}</td>
		<td>{{if .NextUnit}}{{.NextUnit}}{{else}}—{{end}}</td>
		<td>{{if .NextTest}}{{.NextTest}}{{else}}—{{end}}</td>
		<td><span class="status {{.StatusClass}}">{{.StatusLabel}}</span></td>
	</tr>
	{{end}}
	</tbody>"""

content_ov = content_ov.replace(old_ov, new_ov)
with open('templates/courses/course_run_overview.html', 'w') as f:
    f.write(content_ov)

# Update course_run_enrollments.html
with open('templates/courses/course_run_enrollments.html', 'r') as f:
    content_en = f.read()

old_en = """				<form method="post" action="/courses/{{$slug}}/instructor/courseruns/{{$run.ID}}/enrollments/{{.UserID}}/remove/" style="display:inline;">
					<button type="submit" class="btn-secondary" style="font-size:0.8rem;">Remove from run</button>
				</form>"""

new_en = """				<form method="post" action="/courses/{{$slug}}/instructor/courseruns/{{$run.ID}}/enrollments/{{.UserID}}/remove/" style="display:inline;">
					<button type="submit" class="btn-secondary" style="font-size:0.8rem;">Remove from run</button>
				</form>
				{{if .TargetRuns}}
				<form method="post" action="/courses/{{$slug}}/instructor/courseruns/{{$run.ID}}/enrollments/{{.UserID}}/move/" style="display:inline-block; margin-left:10px;">
					<select name="target_run_id" style="font-size:0.8rem;">
						{{range .TargetRuns}}
						<option value="{{.ID}}">{{.Title}}</option>
						{{end}}
					</select>
					<button type="submit" class="btn-secondary" style="font-size:0.8rem;">Move to another run</button>
				</form>
				{{end}}"""

content_en = content_en.replace(old_en, new_en)
with open('templates/courses/course_run_enrollments.html', 'w') as f:
    f.write(content_en)
