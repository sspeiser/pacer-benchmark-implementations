import datetime


class ReqLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        try:
            with open("/tmp/req.log", "a") as f:
                user = getattr(request, "user", None)
                post = dict(request.POST) if request.method == "POST" else {}
                post.pop("csrfmiddlewaretoken", None)
                post.pop("password", None)
                f.write(
                    f"{datetime.datetime.now().isoformat()} {request.method} "
                    f"{request.get_full_path()} user={user} post={post} "
                    f"status={response.status_code}\n"
                )
        except Exception:
            pass
        return response
