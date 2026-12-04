"""
views.py
========
PERFORMS: health probes, written with Django Ninja (registered in Core/urls.py).

  GET /api/v1/health/live      -> is the process up? (touches nothing external)
  GET /api/v1/health/ready     -> can it serve real work? (checks the database)
  GET /api/v1/health/external  -> can we reach external APIs? (ASYNC, concurrent)

All three are public: no authentication, so monitors and orchestrators can
always call them.
"""

import asyncio
import logging
import time

import httpx
from django.conf import settings
from django.db import DatabaseError, connection
from ninja import Field, Query, Router, Schema

from .problems import problem_response

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# ROUTER: groups this app's endpoints. Core/urls.py adds it to the Ninja API
#         under "/health", so "/live" below becomes /api/v1/health/live.
# ---------------------------------------------------------------------------
router = Router(tags=['health'])


# ---------------------------------------------------------------------------
# SCHEMA: shape of a successful health response (Ninja validates it and
#         shows it in the API docs at /api/v1/docs).
# ---------------------------------------------------------------------------
class HealthOut(Schema):
    status: str
    checks: dict[str, str] = {}


# ---------------------------------------------------------------------------
# ENDPOINT: GET /api/v1/health/live
# PERFORMS: answers 200 while the process can serve HTTP. Never touches the DB,
#           so a database outage does not make an orchestrator restart us.
# ---------------------------------------------------------------------------
@router.get('/live', response=HealthOut, summary='Liveness probe')
def live(request):
    return {'status': 'ok'}


# ---------------------------------------------------------------------------
# FUNCTION: database_is_reachable
# PERFORMS: runs "SELECT 1". Returns False (and logs why) if the DB is down.
# ---------------------------------------------------------------------------
def database_is_reachable():
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        return True
    except DatabaseError:
        logger.warning('readiness check: database unreachable', exc_info=True)
        connection.close_if_unusable_or_obsolete()
        return False


# ---------------------------------------------------------------------------
# ENDPOINT: GET /api/v1/health/ready
# PERFORMS: 200 when the database answers, otherwise 503 problem+json so
#           traffic is withheld until the database is back.
# ---------------------------------------------------------------------------
@router.get('/ready', response={200: HealthOut}, summary='Readiness probe')
def ready(request):
    if not database_is_reachable():
        return problem_response(
            503,
            'The database is not reachable.',
            title='Service not ready',
            checks={'database': 'unavailable'},
        )
    return 200, {'status': 'ok', 'checks': {'database': 'ok'}}


# ---------------------------------------------------------------------------
# SETTING FOR TESTS: tests replace this with httpx.MockTransport so no real
#                    network call is made. None = use the real network.
# ---------------------------------------------------------------------------
HTTP_TRANSPORT = None


# ---------------------------------------------------------------------------
# FUNCTION: fetch_many  (async, reusable for later features)
# PERFORMS: calls all URLs AT THE SAME TIME (asyncio.gather), so 5 slow APIs
#           take about as long as the slowest one, not the sum of all five.
#           Returns one result per URL; one failing URL never breaks the rest.
# ---------------------------------------------------------------------------
async def fetch_many(urls, timeout=3.0):
    async def fetch_one(client, url):
        started = time.perf_counter()
        try:
            # httpx's timeout applies to EACH step (connect, read...), so a slow
            # API could still take longer in total. asyncio.timeout is a hard
            # deadline for the whole call: after `timeout` seconds it gives up.
            async with asyncio.timeout(timeout):
                response = await client.get(url)
            return {
                'url': url,
                'ok': response.is_success,
                'status_code': response.status_code,
                'duration_ms': round((time.perf_counter() - started) * 1000, 1),
            }
        # TimeoutError = our hard deadline above; HTTPError = network/HTTP failure.
        except (TimeoutError, httpx.HTTPError) as exc:
            logger.warning('external call failed', extra={'url': url, 'error': repr(exc)})
            return {'url': url, 'ok': False, 'status_code': None, 'error': type(exc).__name__}

    async with httpx.AsyncClient(timeout=timeout, transport=HTTP_TRANSPORT) as client:
        return await asyncio.gather(*(fetch_one(client, url) for url in urls))


# ---------------------------------------------------------------------------
# ENDPOINT: GET /api/v1/health/external?timeout=3   (ASYNC view)
# PERFORMS: checks every URL in settings.EXTERNAL_CHECK_URLS concurrently.
#           "ok" if all answer, "degraded" if any fail. KORA uses this to know
#           whether cloud services are reachable (offline-first, F5/F8).
#           Ninja validates ?timeout: outside 0-10 seconds -> 422 problem+json.
# ---------------------------------------------------------------------------
class ExternalQuery(Schema):
    # gt=0, le=10: Ninja rejects anything outside (0, 10] before our code runs.
    timeout: float = Field(3.0, gt=0, le=10, description='Seconds to wait per URL')


@router.get('/external', response=HealthOut, summary='External API reachability (async)')
async def external(request, query: Query[ExternalQuery]):
    results = await fetch_many(settings.EXTERNAL_CHECK_URLS, timeout=query.timeout)
    checks = {
        r['url']: 'ok' if r['ok'] else f"failed ({r.get('status_code') or r.get('error')})"
        for r in results
    }
    status = 'ok' if all(r['ok'] for r in results) else 'degraded'
    return {'status': status, 'checks': checks}
