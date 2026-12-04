"""
json_logging.py
===============
PERFORMS: formats every log record as one JSON object per line, always with
the current request_id (null outside a request). Wired up in settings.LOGGING.
"""

import json
import logging
from datetime import datetime, timezone

from .request_context import get_request_id

# Attributes every LogRecord has; anything else was passed with extra={...}.
_STANDARD_ATTRS = set(vars(logging.makeLogRecord({}))) | {'message', 'asctime', 'request_id'}


class RequestIDFilter(logging.Filter):
    def filter(self, record):
        # Django logs "django.request" errors after the middleware has finished,
        # so fall back to the ID stored on the request object it passes along.
        record.request_id = get_request_id() or getattr(
            getattr(record, 'request', None), 'request_id', None
        )
        return True


class JSONFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            'ts': datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec='milliseconds'
            ),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
            'request_id': getattr(record, 'request_id', get_request_id()),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith('_'):
                payload[key] = value
        if record.exc_info:
            payload['exc_info'] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)
