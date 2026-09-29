import os


class DebugLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            with open(os.path.join(os.getcwd(), "pacer-debug.log"), "a") as fh:
                fh.write(f"> {request.method} {request.path}\n")
        except Exception:
            pass
        response = self.get_response(request)
        try:
            with open(os.path.join(os.getcwd(), "pacer-debug.log"), "a") as fh:
                fh.write(f"< {response.status_code} {request.method} {request.path}\n")
        except Exception:
            pass
        return response
