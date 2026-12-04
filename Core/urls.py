"""
urls.py (Core)
==============
PERFORMS: creates the ONE Django Ninja API for the whole project.

SimpleApp/urls.py includes this file at "api/v1/", so:
    router "/health" + endpoint "/live"  ->  /api/v1/health/live
Interactive API docs (Swagger UI):          /api/v1/docs

HOW TO ADD A FUTURE APP (e.g. Tasks in F2):
    1. In Tasks/views.py create   router = Router(tags=['tasks'])
    2. Here add                   api.add_router('/tasks', 'Tasks.views.router')
"""

from django.urls import path
from ninja import NinjaAPI

from .problems import install_ninja_problem_handlers

# ---------------------------------------------------------------------------
# NINJA API: the single API object. urls_namespace keeps its URL names unique.
# ---------------------------------------------------------------------------
api = NinjaAPI(
    title='KORA Edge API',
    version='1.0.0',
    description='KORA edge/cloud AI task platform',
    urls_namespace='api-v1',
)

# ---------------------------------------------------------------------------
# ERRORS: Ninja errors (validation 422, 404, 500...) use problem+json too.
# ---------------------------------------------------------------------------
install_ninja_problem_handlers(api)

# ---------------------------------------------------------------------------
# ROUTERS: one line per app. Core's health endpoints live under /health.
# ---------------------------------------------------------------------------
api.add_router('/health', 'Core.views.router')

urlpatterns = [
    path('', api.urls),
]
