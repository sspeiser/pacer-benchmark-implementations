from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from django.http import HttpRequest, HttpResponse

LOG_PATH = "/tmp/pacer_debug.log"


class DebugLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if (
            request.method == "POST"
            and re.search(r"/instructor/courseruns(/new/|/\d+/edit/|/\d+/testdates/|/\d+/create-test-dates/)$", request.path)
        ):
            import datetime

            with open(LOG_PATH, "a") as f:
                f.write(
                    f"{datetime.datetime.now():%H:%M:%S} {request.method} {request.path}\n"
                )
                try:
                    body = request.body.decode("utf-8", "replace")[:1200]
                    f.write(f"  body: {body}\n")
                except Exception as exc:  # pragma: no cover
                    f.write(f"  (body error {exc})\n")
        response = self.get_response(request)
        if (
            request.method == "POST"
            and re.search(r"/instructor/courseruns(/new/|/\d+/edit/|/\d+/testdates/|/\d+/create-test-dates/)$", request.path)
        ):
            with open(LOG_PATH, "a") as f:
                f.write(f"  -> {response.status_code} {getattr(response, 'url', '')}\n\n")
        return response
