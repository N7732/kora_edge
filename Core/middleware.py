"""
middleware.py
=============
PERFORMS:
  - RequestIDMiddleware: gives every request an ID, returns it in the
    X-Request-ID header and writes one JSON access-log line containing it.
  - ProblemDetailsMiddleware: makes every error response problem+json.
"""

import logging
import re
import time
import uuid

from .problems import PROBLEM_CONTENT_TYPE, convert_to_problem
from .request_context import _request_id

REQUEST_ID_HEADER = 'X-Request-ID'
# A caller's ID is reused only if it is short and safe to write into logs.
_SAFE_REQUEST_ID = re.compile(r'^[A-Za-z0-9._-]{1,128}$')

access_logger = logging.getLogger('kora.request')


class RequestIDMiddleware:
    """Must be FIRST in MIDDLEWARE so even error responses get the header."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get(REQUEST_ID_HEADER, '')
        request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        request.request_id = request_id
        token = _request_id.set(request_id)
        started = time.perf_counter()
        try:
            response = self.get_response(request)
            response[REQUEST_ID_HEADER] = request_id
            access_logger.info(
                'request finished',
                extra={
                    'method': request.method,
                    'path': request.path,
                    'status': response.status_code,
                    'duration_ms': round((time.perf_counter() - started) * 1000, 2),
                },
            )
            return response
        finally:
            _request_id.reset(token)


class ProblemDetailsMiddleware:
    """Convert every 4xx/5xx response into application/problem+json.

    The Django admin is an HTML interface, so its pages are left alone.
    """

    SKIP_PREFIXES = ('/admin/',)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            response.status_code < 400
            or getattr(response, 'streaming', False)
            or response.get('Content-Type', '').startswith(PROBLEM_CONTENT_TYPE)
            or request.path.startswith(self.SKIP_PREFIXES)
        ):
            return response
        return convert_to_problem(response)
