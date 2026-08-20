from __future__ import annotations

import datetime
import os
import re


LOG_PATH = os.path.join(os.getcwd(), "pacer_reqlog.log")


class DebugLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        log = (
            request.method == "POST"
            or re.search(r"results$", request.path)
            or re.search(r"/tests(/|$)", request.path)
        )
        if log:
            with open(LOG_PATH, "a") as f:
                f.write(f"{datetime.datetime.now():%H:%M:%S} {request.method} {request.path}\n")
            if request.method == "POST":
                f_body = None
                try:
                    f_body = request.body.decode("utf-8", "replace")
                except Exception:
                    pass
                with open(LOG_PATH, "a") as g:
                    g.write(f"  body: {f_body[:3000]}\n")
        response = self.get_response(request)
        if log:
            with open(LOG_PATH, "a") as f:
                f.write(f"  -> {response.status_code} {getattr(response, 'url', '')}\n\n")
        return response
