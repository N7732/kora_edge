import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework.authtoken.models import Token
from django.test import RequestFactory, override_settings
from rest_framework.test import APITestCase

from .utils import get_client_ip
from .models import AuditLog, Organization, OrganizationMember, PasswordResetToken

User = get_user_model()
STRONG_PW = "Str0ng-Passw0rd!"


class BaseAPITest(APITestCase):
    def setUp(self):
        cache.clear()  # reset rate-limit counters between tests
        self.rep = User.objects.create_user(
            username="rep", email="rep@example.com", password=STRONG_PW,
            first_name="Rita", is_representative=True,
        )
        self.org = Organization.objects.create(
            name="Acme", address="Kigali", phone="0780000000",
            email="acme@example.com", location="Kigali", representative=self.rep,
        )

    def login(self, email, password=STRONG_PW):
        r = self.client.post("/api/login/", {"email": email, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return r


class AuthTests(BaseAPITest):
    def test_login_success_case_insensitive(self):
        r = self.login("REP@example.com")
        self.assertEqual(r.data["user"]["email"], "rep@example.com")
        self.assertTrue(r.data["user"]["is_representative"])

    def test_login_wrong_password(self):
        r = self.client.post("/api/login/", {"email": "rep@example.com", "password": "nope"}, format="json")
        self.assertEqual(r.status_code, 401)

    def test_login_unknown_email(self):
        r = self.client.post("/api/login/", {"email": "x@example.com", "password": "nope"}, format="json")
        self.assertEqual(r.status_code, 401)

    def test_me_requires_auth(self):
        self.assertEqual(self.client.get("/api/me/").status_code, 401)

    def test_me_and_logout(self):
        self.login("rep@example.com")
        self.assertEqual(self.client.get("/api/me/").data["username"], "rep")
        self.assertEqual(self.client.post("/api/logout/").status_code, 200)
        self.assertFalse(Token.objects.filter(user=self.rep).exists())
        self.assertEqual(self.client.get("/api/me/").status_code, 401)


class OrganizationAndMemberTests(BaseAPITest):
    def test_rep_creates_org(self):
        self.login("rep@example.com")
        r = self.client.post("/api/organizations/", {
            "name": "Beta", "address": "A", "phone": "1", "email": "beta@example.com", "location": "L",
        }, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["representative"], self.rep.id)
        self.assertEqual(len(self.client.get("/api/organizations/").data), 2)

    def test_duplicate_org_email_rejected(self):
        self.login("rep@example.com")
        r = self.client.post("/api/organizations/", {
            "name": "Dup", "address": "A", "phone": "1", "email": "ACME@example.com", "location": "L",
        }, format="json")
        self.assertEqual(r.status_code, 400)

    def test_register_member_flow(self):
        self.login("rep@example.com")
        r = self.client.post("/api/members/register/", {
            "organization": self.org.id, "email": "Member@Example.com",
            "first_name": "Mo", "password": STRONG_PW,
        }, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        member = User.objects.get(email="member@example.com")
        self.assertFalse(member.is_representative)
        self.assertTrue(OrganizationMember.objects.filter(user=member, organization=self.org).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(STRONG_PW, mail.outbox[0].body)

        # Rep dashboard
        d = self.client.get("/api/dashboard/").data
        self.assertEqual(d["role"], "representative")
        self.assertEqual(d["organizations"][0]["name"], "Acme")

        # Member logs in and sees member dashboard
        self.client.credentials()
        self.login("member@example.com")
        d = self.client.get("/api/dashboard/").data
        self.assertEqual(d, {"role": "member", "organizations": [{"id": self.org.id, "name": "Acme"}]})

        # Member can't register members or create orgs
        r = self.client.post("/api/members/register/", {
            "organization": self.org.id, "email": "x@example.com", "password": STRONG_PW,
        }, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.client.post("/api/organizations/", {
            "name": "X", "address": "A", "phone": "1", "email": "x@example.com", "location": "L",
        }, format="json")
        self.assertEqual(r.status_code, 403)

    def test_register_member_validation(self):
        self.login("rep@example.com")
        other_rep = User.objects.create_user(username="o", email="o@example.com", password=STRONG_PW, is_representative=True)
        other_org = Organization.objects.create(
            name="Other", address="A", phone="1", email="other@example.com", location="L", representative=other_rep,
        )
        cases = [
            {"organization": other_org.id, "email": "a@example.com", "password": STRONG_PW},  # not owner
            {"organization": self.org.id, "email": "rep@example.com", "password": STRONG_PW},  # dup email
            {"organization": self.org.id, "email": "b@example.com", "password": "12345678"},  # weak pw
        ]
        for payload in cases:
            r = self.client.post("/api/members/register/", payload, format="json")
            self.assertEqual(r.status_code, 400, payload)
        self.assertEqual(len(mail.outbox), 0)

    def test_register_member_rolls_back_when_email_fails(self):
        self.login("rep@example.com")
        with mock.patch("Accounts.views.EmailMultiAlternatives.send", side_effect=OSError("smtp down")),                 self.assertLogs("Accounts.views", level="ERROR"):  # expected; keeps test output clean
            r = self.client.post("/api/members/register/", {
                "organization": self.org.id, "email": "c@example.com", "password": STRONG_PW,
            }, format="json")
        self.assertEqual(r.status_code, 503)
        self.assertFalse(User.objects.filter(email="c@example.com").exists())


class PasswordResetTests(BaseAPITest):
    def _request_token(self):
        r = self.client.post("/api/password-reset/", {"email": "rep@example.com"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        return re.search(r"/reset-password/([^/\s]+)/", mail.outbox[0].body).group(1)

    def test_unknown_email_same_response(self):
        r = self.client.post("/api/password-reset/", {"email": "nobody@example.com"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_full_reset_flow(self):
        self.login("rep@example.com")
        self.client.credentials()
        token = self._request_token()

        r = self.client.post(f"/api/password-reset/{token}/",
                             {"password1": "N3w-Secret-pass", "password2": "N3w-Secret-pass"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(Token.objects.filter(user=self.rep).exists())
        self.login("rep@example.com", "N3w-Secret-pass")

        # Token is single-use
        r = self.client.post(f"/api/password-reset/{token}/",
                             {"password1": "An0ther-pass!", "password2": "An0ther-pass!"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_mismatch_and_weak_password(self):
        token = self._request_token()
        r = self.client.post(f"/api/password-reset/{token}/",
                             {"password1": "N3w-Secret-pass", "password2": "different"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"/api/password-reset/{token}/",
                             {"password1": "password", "password2": "password"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_expired_token(self):
        token = self._request_token()
        PasswordResetToken.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.client.post(f"/api/password-reset/{token}/",
                             {"password1": "N3w-Secret-pass", "password2": "N3w-Secret-pass"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_new_request_invalidates_old_token(self):
        old = self._request_token()
        self.client.post("/api/password-reset/", {"email": "rep@example.com"}, format="json")
        r = self.client.post(f"/api/password-reset/{old}/",
                             {"password1": "N3w-Secret-pass", "password2": "N3w-Secret-pass"}, format="json")
        self.assertEqual(r.status_code, 400)


class ProfileTests(BaseAPITest):
    def test_profile_get_and_patch(self):
        self.login("rep@example.com")
        r = self.client.get("/api/profile/")
        self.assertEqual(r.status_code, 200)
        r = self.client.patch("/api/profile/", {"address": "Huye", "date_of_birth": "2000-01-31"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["address"], "Huye")


class AdminSmokeTest(BaseAPITest):
    def test_admin_pages_load(self):
        User.objects.create_superuser(username="admin", email="admin@example.com", password=STRONG_PW)
        self.client.login(username="admin", password=STRONG_PW)
        for url in ["/admin/", "/admin/Accounts/user/", "/admin/Accounts/user/add/",
                    f"/admin/Accounts/user/{self.rep.id}/change/", "/admin/Accounts/organization/",
                    f"/admin/Accounts/organization/{self.org.id}/change/", "/admin/Accounts/auditlog/",
                    "/admin/Accounts/systemhealthcheck/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


class AuditLogTests(BaseAPITest):
    def setUp(self):
        super().setUp()
        self.member = User.objects.create_user(
            username="mem", email="mem@example.com", password=STRONG_PW,
        )

    def test_actions_are_logged(self):
        self.client.post("/api/login/", {"email": "rep@example.com", "password": "bad"}, format="json")
        self.login("rep@example.com")
        self.client.post("/api/organizations/", {
            "name": "Beta", "address": "A", "phone": "1", "email": "beta@example.com", "location": "L",
        }, format="json")
        self.client.patch("/api/profile/", {"address": "Huye"}, format="json")
        self.client.post("/api/logout/")
        actions = list(AuditLog.objects.filter(user=self.rep).order_by("id").values_list("action", flat=True))
        self.assertEqual(actions, [
            "USER_CREATED", "Failed login attempt", "Logged in", "Created organization Beta",
            "Updated profile", "Logged out",
        ])
        self.assertEqual(
            AuditLog.objects.get(user=self.rep, action="Logged in").ip_address, "127.0.0.1")

    def test_requires_auth(self):
        for url in ["/api/audit-logs/", "/api/audit-logs/me/", "/api/audit-logs/1/"]:
            self.assertEqual(self.client.get(url).status_code, 401, url)

    def test_regular_user_sees_only_own_logs(self):
        AuditLog.objects.all().delete()  # drop USER_CREATED rows for clear counts
        own = AuditLog.objects.create(user=self.member, action="mine")
        other = AuditLog.objects.create(user=self.rep, action="theirs")
        self.login("mem@example.com")  # adds a "Logged in" entry for member

        r = self.client.get("/api/audit-logs/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual({e["user_email"] for e in r.data}, {"mem@example.com"})

        r = self.client.get("/api/audit-logs/me/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data[0]["action"], "Logged in")  # newest first
        self.assertEqual(len(r.data), 2)

        self.assertEqual(self.client.get(f"/api/audit-logs/{own.id}/").status_code, 200)
        self.assertEqual(self.client.get(f"/api/audit-logs/{other.id}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/audit-logs/{own.id}/delete/").status_code, 403)

    def test_admin_sees_all_filters_and_deletes(self):
        User.objects.create_superuser(username="admin", email="admin@example.com", password=STRONG_PW)
        AuditLog.objects.all().delete()  # drop USER_CREATED rows for clear counts
        AuditLog.objects.create(user=self.member, action="alpha")
        log = AuditLog.objects.create(user=self.rep, action="beta")
        self.login("admin@example.com")

        r = self.client.get("/api/audit-logs/")
        self.assertEqual(len(r.data), 3)  # alpha, beta, admin's login
        r = self.client.get("/api/audit-logs/", {"search": "mem@example"})
        self.assertEqual([e["action"] for e in r.data], ["alpha"])
        r = self.client.get("/api/audit-logs/", {"user": self.rep.id})
        self.assertEqual([e["action"] for e in r.data], ["beta"])
        r = self.client.get("/api/audit-logs/", {"ordering": "action"})
        # Upper/lower-case sort order differs: SQLite puts "Logged in" first,
        # PostgreSQL sorts it last (dictionary order). Check what holds on both.
        actions = [e["action"] for e in r.data]
        self.assertEqual(sorted(actions), sorted(["alpha", "beta", "Logged in"]))
        self.assertLess(actions.index("alpha"), actions.index("beta"))

        self.assertEqual(self.client.delete(f"/api/audit-logs/{log.id}/delete/").status_code, 204)
        self.assertFalse(AuditLog.objects.filter(id=log.id).exists())

    def test_member_registration_and_reset_are_logged(self):
        self.login("rep@example.com")
        self.client.post("/api/members/register/", {
            "organization": self.org.id, "email": "new@example.com", "password": STRONG_PW,
        }, format="json")
        self.assertTrue(AuditLog.objects.filter(
            user=self.rep, action="Registered member new@example.com in Acme").exists())

        self.client.credentials()
        self.client.post("/api/password-reset/", {"email": "mem@example.com"}, format="json")
        self.assertTrue(AuditLog.objects.filter(user=self.member, action="Requested password reset").exists())


class ThrottleTests(BaseAPITest):
    def test_login_is_rate_limited(self):
        codes = [
            self.client.post("/api/login/", {"email": "rep@example.com", "password": "bad"}, format="json").status_code
            for _ in range(11)
        ]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    def test_password_reset_is_rate_limited(self):
        codes = [
            self.client.post("/api/password-reset/", {"email": "x@example.com"}, format="json").status_code
            for _ in range(6)
        ]
        self.assertEqual(codes[-1], 429)


class SignalAndUtilsTests(BaseAPITest):
    def test_user_created_is_logged_once(self):
        u = User.objects.create_user(username="s", email="s@example.com", password=STRONG_PW)
        u.first_name = "Changed"
        u.save()  # update must not log again
        self.assertEqual(
            list(AuditLog.objects.filter(user=u).values_list("action", flat=True)),
            ["USER_CREATED"],
        )

    def test_client_ip_ignores_forwarded_header_by_default(self):
        req = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(get_client_ip(req), "10.0.0.1")

    @override_settings(TRUST_X_FORWARDED_FOR=True)
    def test_client_ip_uses_proxy_entry_when_trusted(self):
        req = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 203.0.113.5", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(get_client_ip(req), "203.0.113.5")


@override_settings(FRONTEND_URL="https://app.example.com", SITE_NAME="KORA Edge")
class EmailContentTests(BaseAPITest):
    def _html(self, msg):
        self.assertEqual(len(msg.alternatives), 1)
        html, mimetype = msg.alternatives[0]
        self.assertEqual(mimetype, "text/html")
        self.assertNotIn("{{", html)
        self.assertNotIn('href="#"', html)
        self.assertNotIn("<script", html.lower())
        return html

    def test_welcome_email(self):
        self.login("rep@example.com")
        r = self.client.post("/api/members/register/", {
            "organization": self.org.id, "email": "mo@example.com",
            "first_name": "<b>Mo</b>", "password": STRONG_PW,
        }, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["mo@example.com"])
        self.assertEqual(msg.subject, "Welcome to Acme")
        for text in ("https://app.example.com/login", "mo@example.com", STRONG_PW):
            self.assertIn(text, msg.body)
        html = self._html(msg)
        for text in ('href="https://app.example.com/login"', "mo@example.com", STRONG_PW,
                     "Welcome to <span", "Acme", "KORA Edge"):
            self.assertIn(text, html)
        # user-supplied names are HTML-escaped
        self.assertIn("&lt;b&gt;Mo&lt;/b&gt;", html)
        self.assertNotIn("<b>Mo</b>", html)

    def test_password_reset_email(self):
        self.client.post("/api/password-reset/", {"email": "rep@example.com"}, format="json")
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["rep@example.com"])
        self.assertEqual(msg.subject, "Reset your password")
        token = re.search(r"/reset-password/([^/\s]+)/", msg.body).group(1)
        url = f"https://app.example.com/reset-password/{token}/"
        self.assertIn(url, msg.body)
        html = self._html(msg)
        self.assertEqual(html.count(f'href="{url}"'), 2)  # button + fallback link
        self.assertIn("Hi Rita", html)
        self.assertIn("30 minutes", html)
        # the link in the email actually works
        r = self.client.post(f"/api/password-reset/{token}/",
                             {"password1": "N3w-Secret-pass", "password2": "N3w-Secret-pass"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
