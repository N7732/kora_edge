"""
problems.py
===========
PERFORMS: builds RFC 9457 "problem details" error responses (application/problem+json).

Shape: {"type", "title", "status", "detail", "request_id", ...extra members}
"""

import json
from http import HTTPStatus

from django.http import JsonResponse

from .request_context import get_request_id

PROBLEM_CONTENT_TYPE = 'application/problem+json'

# Used when the original error response gives no usable message (e.g. an HTML page).
DEFAULT_DETAILS = {
    400: 'The request could not be understood or contains invalid fields.',
    401: 'Authentication credentials were missing or invalid.',
    403: 'You do not have permission to perform this action.',
    404: 'The requested resource was not found.',
    405: 'This HTTP method is not allowed on this resource.',
    429: 'Too many requests. Please slow down.',
    500: 'An unexpected error occurred.',
    503: 'The service is temporarily unavailable.',
}


def _phrase(status):
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return 'Error'


def problem_response(status, detail=None, title=None, **extra):
    body = {
        'type': 'about:blank',
        'title': title or _phrase(status),
        'status': status,
        'detail': detail or DEFAULT_DETAILS.get(status, _phrase(status)),
        'request_id': get_request_id(),
        **extra,
    }
    return JsonResponse(body, status=status, content_type=PROBLEM_CONTENT_TYPE)


def convert_to_problem(response):
    """Turn any error response (DRF JSON, Django HTML page, ...) into problem+json.

    - {"detail": "..."}            -> detail kept
    - {"field": ["error", ...]}    -> errors={...} (DRF validation errors)
    - HTML / anything else         -> a safe generic detail (internals never leak)
    Headers such as WWW-Authenticate and Retry-After are preserved.
    """
    status = response.status_code
    detail = None
    extra = {}

    if response.get('Content-Type', '').startswith('application/json'):
        try:
            data = json.loads(response.content)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get('detail'), str):
            detail = data.pop('detail')
            data.pop('code', None)
        if data:
            extra['errors'] = data
            if detail is None and status == 400:
                detail = 'The request contains invalid fields.'

    new = problem_response(status, detail, **extra)
    for header, value in response.items():
        if header.lower() not in ('content-type', 'content-length'):
            new[header] = value
    new.cookies = response.cookies
    return new


# ---------------------------------------------------------------------------
# FUNCTION: install_ninja_problem_handlers
# PERFORMS: tells the Ninja API (Core/urls.py) to answer every error with
#           problem+json instead of Ninja's default {"detail": ...} body.
#             - ValidationError -> 422 with "errors" listing each bad field
#             - HttpError       -> its own status (e.g. 400 for malformed JSON)
#             - Http404         -> 404
#             - anything else   -> 500, logged with traceback, no internals leaked
# ---------------------------------------------------------------------------

def install_ninja_problem_handlers(api):
    import logging

    from django.http import Http404
    from ninja.errors import HttpError, ValidationError

    logger = logging.getLogger('kora.errors')

    @api.exception_handler(ValidationError)
    def _validation_error(request, exc):
        return problem_response(
            422,
            'The request contains invalid or missing fields.',
            title='Validation failed',
            errors=exc.errors,
        )

    @api.exception_handler(HttpError)
    def _http_error(request, exc):
        return problem_response(exc.status_code, str(exc))

    @api.exception_handler(Http404)
    def _not_found(request, exc):
        return problem_response(404)

    @api.exception_handler(Exception)
    def _unhandled(request, exc):
        logger.exception('unhandled API error')
        return problem_response(500)
