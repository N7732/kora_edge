"""
tests.py (Core)
===============
F0 acceptance tests: health probes (Django Ninja, incl. async external calls),
request IDs in headers and JSON logs,
problem+json errors, and settings safety.
"""

import asyncio
import io
import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

import httpx
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from .json_logging import JSONFormatter, RequestIDFilter

PROBLEM = 'application/problem+json'
HEX_ID = re.compile(r'^[0-9a-f]{32}$')


class ProblemAssertions:
    def assertProblem(self, response, status):
        self.assertEqual(response.status_code, status)
        self.assertEqual(response['Content-Type'], PROBLEM)
        body = json.loads(response.content)
        self.assertEqual(body['status'], status)
        self.assertTrue(body['title'])
        self.assertTrue(body['detail'])
        self.assertEqual(body['request_id'], response['X-Request-ID'])
        return body


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
class HealthTests(ProblemAssertions, TestCase):
    def test_live_returns_200_without_touching_the_database(self):
        with self.assertNumQueries(0):
            r = self.client.get('/api/v1/health/live')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'status': 'ok', 'checks': {}})

    def test_ready_returns_200_when_database_is_reachable(self):
        r = self.client.get('/api/v1/health/ready')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'status': 'ok', 'checks': {'database': 'ok'}})

    def test_ready_returns_503_problem_when_database_is_down(self):
        with mock.patch(
            'Core.views.connection.cursor',
            side_effect=OperationalError('connection refused'),
        ):
            r = self.client.get('/api/v1/health/ready')
        body = self.assertProblem(r, 503)
        self.assertEqual(body['checks'], {'database': 'unavailable'})

    def test_probes_need_no_authentication(self):
        r = APIClient().get('/api/v1/health/live')
        self.assertEqual(r.status_code, 200)


# ---------------------------------------------------------------------------
# Request ID + JSON logging
# ---------------------------------------------------------------------------
class RequestIDTests(TestCase):
    def setUp(self):
        self.stream = io.StringIO()
        self.handler = logging.StreamHandler(self.stream)
        self.handler.addFilter(RequestIDFilter())
        self.handler.setFormatter(JSONFormatter())
        logging.getLogger().addHandler(self.handler)
        self.addCleanup(logging.getLogger().removeHandler, self.handler)
        # Independent of LOG_LEVEL: make sure the INFO access line is emitted.
        access = logging.getLogger('kora.request')
        self.addCleanup(access.setLevel, access.level)
        access.setLevel(logging.INFO)

    def log_lines(self):
        return [json.loads(line) for line in self.stream.getvalue().splitlines() if line]

    def test_every_response_gets_a_generated_request_id(self):
        r = self.client.get('/api/v1/health/live')
        self.assertRegex(r['X-Request-ID'], HEX_ID)

    def test_error_responses_also_get_a_request_id(self):
        r = self.client.get('/api/me/')  # 401: not logged in
        self.assertEqual(r.status_code, 401)
        self.assertRegex(r['X-Request-ID'], HEX_ID)

    def test_well_formed_incoming_request_id_is_reused(self):
        r = self.client.get('/api/v1/health/live', headers={'X-Request-ID': 'trace-abc.123'})
        self.assertEqual(r['X-Request-ID'], 'trace-abc.123')

    def test_unsafe_incoming_request_id_is_replaced(self):
        r = self.client.get('/api/v1/health/live', headers={'X-Request-ID': 'bad id;drop'})
        self.assertRegex(r['X-Request-ID'], HEX_ID)

    def test_same_request_id_appears_in_the_json_log_line(self):
        r = self.client.get('/api/v1/health/live')
        access = [x for x in self.log_lines() if x['logger'] == 'kora.request']
        self.assertEqual(len(access), 1)
        line = access[0]
        self.assertEqual(line['request_id'], r['X-Request-ID'])
        self.assertEqual(line['method'], 'GET')
        self.assertEqual(line['path'], '/api/v1/health/live')
        self.assertEqual(line['status'], 200)
        self.assertLessEqual({'ts', 'level', 'message', 'duration_ms'}, set(line))


# ---------------------------------------------------------------------------
# problem+json errors
# ---------------------------------------------------------------------------
class ProblemDetailsTests(ProblemAssertions, TestCase):
    def setUp(self):
        self.api = APIClient()

    def test_unknown_url_returns_problem_json_not_html(self):
        self.assertProblem(self.client.get('/no-such-page/'), 404)

    def test_drf_validation_error_returns_problem_json_with_field_errors(self):
        r = self.api.post('/api/login/', {}, format='json')
        body = self.assertProblem(r, 400)
        self.assertIn('errors', body)

    def test_malformed_json_returns_problem_json(self):
        r = self.api.post('/api/login/', '{not json', content_type='application/json')
        self.assertProblem(r, 400)

    def test_unauthenticated_returns_problem_json(self):
        body = self.assertProblem(self.api.get('/api/me/'), 401)
        self.assertIn('credentials', body['detail'].lower())

    def test_view_error_response_is_converted_and_message_kept(self):
        get_user_model().objects.create_user('u', 'u@example.com', 'Correct-Pass-123')
        r = self.api.post(
            '/api/login/', {'email': 'u@example.com', 'password': 'wrong'}, format='json'
        )
        body = self.assertProblem(r, 401)
        self.assertEqual(body['detail'], 'Invalid email or password.')

    def test_unhandled_exception_returns_problem_json_without_leaking_details(self):
        client = self.client_class(raise_request_exception=False)
        with mock.patch(
            'Core.views.database_is_reachable', side_effect=RuntimeError('secret internal')
        ):
            r = client.get('/api/v1/health/ready')
        body = self.assertProblem(r, 500)
        self.assertNotIn('secret internal', r.content.decode())
        self.assertEqual(body['detail'], 'An unexpected error occurred.')


# ---------------------------------------------------------------------------
# Django Ninja + async external API calls (Core/urls.py, Core/views.py)
# httpx.MockTransport stands in for the internet: no real network calls.
# ---------------------------------------------------------------------------
URLS = ['https://api-one.test/', 'https://api-two.test/', 'https://api-three.test/']


def mock_transport(handler):
    return mock.patch('Core.views.HTTP_TRANSPORT', httpx.MockTransport(handler))


@override_settings(EXTERNAL_CHECK_URLS=URLS)
class NinjaAsyncTests(ProblemAssertions, TestCase):
    def test_api_docs_page_is_served_by_ninja(self):
        self.assertEqual(self.client.get('/api/v1/docs').status_code, 200)
        schema = self.client.get('/api/v1/openapi.json').json()
        self.assertIn('/api/v1/health/external', schema['paths'])

    def test_external_all_reachable_returns_ok(self):
        with mock_transport(lambda request: httpx.Response(200)):
            r = self.client.get('/api/v1/health/external')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'status': 'ok', 'checks': {u: 'ok' for u in URLS}})

    def test_external_one_failing_api_returns_degraded_but_others_still_checked(self):
        def handler(request):
            if request.url.host == 'api-two.test':
                raise httpx.ConnectError('down', request=request)
            return httpx.Response(200)

        with mock_transport(handler):
            body = self.client.get('/api/v1/health/external').json()
        self.assertEqual(body['status'], 'degraded')
        self.assertEqual(body['checks']['https://api-one.test/'], 'ok')
        self.assertEqual(body['checks']['https://api-two.test/'], 'failed (ConnectError)')
        self.assertEqual(body['checks']['https://api-three.test/'], 'ok')

    def test_external_calls_run_concurrently_not_one_after_another(self):
        async def slow_handler(request):
            await asyncio.sleep(0.5)  # each external API takes 0.5 s
            return httpx.Response(200)

        with mock_transport(slow_handler):
            started = time.perf_counter()
            r = self.client.get('/api/v1/health/external')
            elapsed = time.perf_counter() - started
        self.assertEqual(r.json()['status'], 'ok')
        # One after another would take 3 x 0.5 = 1.5 s; concurrently about 0.5 s.
        self.assertLess(elapsed, 1.2)

    def test_slow_external_api_is_cut_off_at_the_timeout(self):
        async def very_slow_handler(request):
            await asyncio.sleep(5)  # an API that hangs
            return httpx.Response(200)

        with mock_transport(very_slow_handler):
            started = time.perf_counter()
            body = self.client.get('/api/v1/health/external?timeout=0.3').json()
            elapsed = time.perf_counter() - started
        self.assertEqual(body['status'], 'degraded')
        self.assertEqual(set(body['checks'].values()), {'failed (TimeoutError)'})
        self.assertLess(elapsed, 2)  # gave up after ~0.3 s, did not wait 5 s

    def test_ninja_validation_error_returns_problem_json(self):
        r = self.client.get('/api/v1/health/external?timeout=99')
        body = self.assertProblem(r, 422)
        self.assertEqual(body['title'], 'Validation failed')
        self.assertEqual(body['errors'][0]['loc'][-1], 'timeout')

    def test_request_id_reaches_async_view_logs(self):
        def handler(request):
            raise httpx.ConnectError('down', request=request)

        # Capture log lines exactly as production writes them (JSON + request_id).
        stream = io.StringIO()
        capture = logging.StreamHandler(stream)
        capture.addFilter(RequestIDFilter())
        capture.setFormatter(JSONFormatter())
        views_logger = logging.getLogger('Core.views')
        views_logger.addHandler(capture)
        self.addCleanup(views_logger.removeHandler, capture)
        # Independent of LOG_LEVEL: make sure WARNING lines are emitted.
        self.addCleanup(views_logger.setLevel, views_logger.level)
        views_logger.setLevel(logging.WARNING)

        with mock_transport(handler):
            r = self.client.get('/api/v1/health/external')
        lines = [json.loads(x) for x in stream.getvalue().splitlines()]
        self.assertEqual(len(lines), 3)  # one warning per failed external API
        for line in lines:
            self.assertEqual(line['message'], 'external call failed')
            self.assertEqual(line['request_id'], r['X-Request-ID'])


# ---------------------------------------------------------------------------
# Settings safety (run in a clean subprocess so .env / CI env cannot interfere)
# ---------------------------------------------------------------------------
BASE_DIR = Path(settings.BASE_DIR)
PRINT_DEBUG = 'import django; django.setup(); from django.conf import settings; print(settings.DEBUG)'


def run_settings(**env_vars):
    env = {k: v for k, v in os.environ.items() if not k.startswith('DJANGO_')}
    env.update(
        DJANGO_SETTINGS_MODULE='SimpleApp.settings',
        DJANGO_ENV_FILE=str(BASE_DIR / 'does-not-exist.env'),  # ignore the local .env
        **env_vars,
    )
    return subprocess.run(
        [sys.executable, '-c', PRINT_DEBUG],
        cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=120,
    )


class SettingsSafetyTests(SimpleTestCase):
    def test_debug_defaults_to_false_when_not_set(self):
        r = run_settings(DJANGO_SECRET_KEY='test-only')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), 'False')

    def test_debug_true_only_when_environment_says_so(self):
        r = run_settings(DJANGO_SECRET_KEY='test-only', DJANGO_DEBUG='True')
        self.assertEqual(r.stdout.strip(), 'True', r.stderr)

    def test_missing_secret_key_refuses_to_start(self):
        r = run_settings()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('DJANGO_SECRET_KEY is not set', r.stderr)

    def test_custom_user_model_is_active(self):
        self.assertEqual(settings.AUTH_USER_MODEL, 'Accounts.User')
        self.assertTrue(get_user_model()._meta.get_field('email').unique)


# ---------------------------------------------------------------------------
# kora_domain must stay framework-free (ADR-002)
# ---------------------------------------------------------------------------
FORBIDDEN_IMPORTS = {'django', 'rest_framework', 'corsheaders', 'django_filters', 'ninja'}


def _top_level_imports(source):
    import ast

    modules = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules |= {alias.name.split('.')[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module.split('.')[0])
    return modules


class DomainPurityTests(SimpleTestCase):
    def test_kora_domain_has_no_framework_imports(self):
        domain_dir = BASE_DIR / 'kora_domain'
        files = list(domain_dir.rglob('*.py'))
        self.assertTrue(files, 'kora_domain package should exist')
        offenders = {
            str(path.relative_to(domain_dir)): sorted(bad)
            for path in files
            if (bad := _top_level_imports(path.read_text(encoding='utf-8')) & FORBIDDEN_IMPORTS)
        }
        self.assertEqual(offenders, {})
