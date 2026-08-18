import datetime

LOG = "/tmp/pacer_reqlog.txt"


class RequestLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = datetime.datetime.now().isoformat()
        try:
            response = self.get_response(request)
        except Exception as e:
            with open(LOG, "a") as f:
                f.write(f"{start} {request.method} {request.path} ?? {type(e).__name__} {e}\n")
            raise
        with open(LOG, "a") as f:
            user = request.user.username if request.user.is_authenticated else "-"
            body_hint = (request.POST.getlist("course_user_id") if request.method == "POST" else "")
            f.write(
                f"{start} {request.method} {request.path} -> {response.status_code} user={user} post={body_hint}\n"
            )
        return response
