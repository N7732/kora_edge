"""
request_context.py
==================
PERFORMS: holds the current request's ID so logging and error responses can use it.

A ContextVar (not a thread-local) is used so the value stays correct under
ASGI/async views, where many requests share one thread.
"""

from contextvars import ContextVar

_request_id = ContextVar('request_id', default=None)


def get_request_id():
    return _request_id.get()
