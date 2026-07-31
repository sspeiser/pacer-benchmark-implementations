import re

with open("handlers/instructor.go", "r") as f:
    lines = f.readlines()

mutations = [
    ("ApproveAccessRequest", "/courses/%s/instructor/requests"),
    ("RejectAccessRequest", "/courses/%s/instructor/requests"),
    ("RemoveParticipant", "/courses/%s/instructor/participants"),
    ("ChangeParticipantPace", "/courses/%s/instructor/participants"),
    ("CourseRunCreate", "/courses/%s/instructor/courseruns/new/"),
    ("CourseRunUpdate", "/courses/%s/instructor/courseruns/%d/edit/"),
    ("CourseRunEnroll", "/courses/%s/instructor/courseruns/%d/enrollments"),
    ("CourseRunUnenroll", "/courses/%s/instructor/courseruns/%d/enrollments"),
    ("CourseRunMove", "/courses/%s/instructor/courseruns/%d/enrollments"),
]

def fix_mutations(lines):
    result = []
    i = 0
    while i < len(lines):
        line = lines[i]
        result.append(line)

        # Check if this line is a mutation function start
        found_mutation = None
        for name, url in mutations:
            if f"func {name}" in line and "http.HandlerFunc" in line:
                found_mutation = (name, url)
                break

        if found_mutation:
            # We are inside a mutation function. Look for getCourseContext call.
            name, url = found_mutation
            j = i + 1
            while j < len(lines) and "}" not in lines[j]: # approximation of function body
                if "getCourseContext" in lines[j]:
                    # Found the check! Now find where it ends.
                    k = j + 1
                    while k < len(lines) and ("{" in lines[k] or lines[k].strip() == "" or lines[k].strip() == "return" or lines[k].strip() == "}"):
                        if lines[k].strip() == "}":
                            # Found end of if block! Insert our privilege check here.
                            user_check = (
                                f"\n\t\tuser := MustGetUser(r)\n"
                                f"\t\tif !isPrivileged(user, cu) {{\n"
                                f"\t\t\tSetFlash(w, FlashMessage{{Type: \"error\", Message: \"Only instructors can change enrollments.\"}})\n"
                                f"\t\t\thttp.Redirect(w, r, {url}, http.StatusFound)\n"
                                f"\t\t\treturn\n"
                                f"\t\t}}\n"
                            )
                            # We can't easily modify the list we are iterating over if we don't use indices carefully.
                            # But we can just mark this spot for injection.
                            lines[k] = lines[k] + user_check
                            break
                        k += 1
                    # Once we've fixed it, we continue.- but wait, getCourseContext might appear multiple times? No.
                j += 1
        i += 1
    return result

fixed_lines = fix_mutations(lines)
with open("handlers/instructor.go.new", "w") as f:
    f.writelines(fixed_lines)
