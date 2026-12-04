"""
views.py
========
PERFORMS: all API endpoints — login, logout, dashboard, member registration,
          password reset. Email logic is inline (no extra files).
"""

import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.contrib.auth import get_user_model, authenticate
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone

from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    PasswordResetToken, Organization, OrganizationMember, UserProfile, AuditLog,
)
from .serializers import (
    LoginSerializer, UserSerializer, OrganizationSerializer,
    RegisterMemberSerializer, PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer, UserProfileSerializer,
    AuditLogSerializer,
)

from rest_framework import generics, permissions, filters
from .utils import get_client_ip

User = get_user_model()
logger = logging.getLogger(__name__)

TOKEN_TTL_MINUTES = 30


def _frontend_url(path: str) -> str:
    return settings.FRONTEND_URL.rstrip("/") + path


# ---------------------------------------------------------------------------
# FUNCTION: log_action
# PERFORMS: writes an AuditLog entry. Never breaks the request if it fails.
# ---------------------------------------------------------------------------
def log_action(request, user, action):
    try:
        AuditLog.objects.create(
            user=user,
            action=action[:255],
            ip_address=get_client_ip(request),
        )
    except Exception:
        logger.exception("Failed to write audit log: %s", action)


# ===========================================================================
#  AUTH
# ===========================================================================

# ---------------------------------------------------------------------------
# ENDPOINT: POST /api/login/
# PERFORMS: validates credentials, returns auth token + user data.
# ---------------------------------------------------------------------------
class LoginAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]

        user_obj = User.objects.filter(email__iexact=email).first()
        user = None
        if user_obj:
            user = authenticate(request, username=user_obj.username, password=password)
        else:
            # Run the hasher anyway so response time doesn't reveal unknown emails.
            User().set_password(password)

        if not user:
            if user_obj:
                log_action(request, user_obj, "Failed login attempt")
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        token, _ = Token.objects.get_or_create(user=user)
        log_action(request, user, "Logged in")
        return Response(
            {"token": token.key, "user": UserSerializer(user).data},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# ENDPOINT: POST /api/logout/
# PERFORMS: deletes the user's auth token.
# ---------------------------------------------------------------------------
class LogoutAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        log_action(request, request.user, "Logged out")
        return Response({"detail": "Logged out."}, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# ENDPOINT: GET /api/me/
# PERFORMS: returns the current logged-in user's data.
# ---------------------------------------------------------------------------
class MeAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


# ===========================================================================
#  DASHBOARD
# ===========================================================================

# ---------------------------------------------------------------------------
# ENDPOINT: GET /api/dashboard/
# PERFORMS: returns role-based summary for the logged-in user.
# ---------------------------------------------------------------------------
class DashboardAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if user.is_representative:
            orgs = Organization.objects.filter(representative=user)
            data = {
                "role": "representative",
                "organizations": OrganizationSerializer(orgs, many=True).data,
            }
        else:
            memberships = OrganizationMember.objects.filter(user=user).select_related("organization")
            data = {
                "role": "member",
                "organizations": [
                    {"id": m.organization.id, "name": m.organization.name}
                    for m in memberships
                ],
            }
        return Response(data)


# ===========================================================================
#  MEMBER REGISTRATION  (representative only)
# ===========================================================================

# ---------------------------------------------------------------------------
# ENDPOINT: POST /api/members/register/
# PERFORMS: representative creates a member, attaches to their org,
#           sends a welcome email with credentials.
# ---------------------------------------------------------------------------
class RegisterMemberAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not request.user.is_representative:
            return Response(
                {"detail": "Only representatives can register members."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = RegisterMemberSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        org = data["_org"]

        # Create the member + membership; roll back if the email can't be sent.
        try:
            with transaction.atomic():
                member = User.objects.create_user(
                    username=data["email"].split("@")[0][:140] + secrets.token_hex(3),
                    email=data["email"],
                    password=data["password"],
                    first_name=data.get("first_name", ""),
                    last_name=data.get("last_name", ""),
                    phone=data.get("phone", ""),
                    is_representative=False,
                )
                OrganizationMember.objects.create(organization=org, user=member)
                _send_member_welcome_email(member, org, data["password"])
        except Exception:
            logger.exception("Failed to register member %s", data["email"])
            return Response(
                {"detail": "Could not create the member or send the welcome email."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        log_action(request, request.user, f"Registered member {member.email} in {org.name}")
        return Response(
            {"detail": "Member created and emailed.", "user": UserSerializer(member).data},
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# FUNCTION: _send_member_welcome_email
# PERFORMS: sends the new member their login email + temp password.
# ---------------------------------------------------------------------------
def _send_member_welcome_email(member, org, temp_password):
    login_url = _frontend_url("/login")
    context = {
        "first_name": member.first_name or member.email,
        "organization": org.name,
        "login_url": login_url,
        "email": member.email,
        "temp_password": temp_password,
        "site_name": settings.SITE_NAME,
    }
    # Your template: Accounts/templates/Welcomeemail/welcome.html
    html_body = render_to_string("Welcomeemail/welcome.html", context)
    text_body = (
        f"Hi {context['first_name']},\n\n"
        f"You were registered by {org.name}.\n"
        f"Login: {login_url}\n"
        f"Email: {member.email}\n"
        f"Password: {temp_password}\n"
    )
    msg = EmailMultiAlternatives(
        subject=f"Welcome to {org.name}",
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[member.email],
    )
    msg.attach_alternative(html_body, "text/html")
    msg.send(fail_silently=False)


# ===========================================================================
#  PASSWORD RESET
# ===========================================================================

def _hash_token(raw_token: str) -> str:
    return hashlib.sha256((settings.SECRET_KEY + raw_token).encode()).hexdigest()


def _create_reset_token(user):
    PasswordResetToken.objects.filter(user=user, used=False).update(used=True)
    raw_token = secrets.token_urlsafe(32)
    PasswordResetToken.objects.create(
        user=user,
        token_hash=_hash_token(raw_token),
        expires_at=timezone.now() + timedelta(minutes=TOKEN_TTL_MINUTES),
    )
    return raw_token


def _validate_reset_token(raw_token: str):
    try:
        record = PasswordResetToken.objects.get(
            token_hash=_hash_token(raw_token), used=False
        )
    except PasswordResetToken.DoesNotExist:
        return None
    if record.expires_at < timezone.now():
        record.used = True
        record.save(update_fields=["used"])
        return None
    return record


def _send_reset_email(user, raw_token):
    # Frontend page that collects the new password and POSTs it to
    # /api/password-reset/<token>/
    reset_url = _frontend_url(f"/reset-password/{raw_token}/")
    context = {
        "first_name": user.first_name or user.username,
        "reset_url": reset_url,
        "expires_minutes": TOKEN_TTL_MINUTES,
        "site_name": settings.SITE_NAME,
    }
    # Your template: Accounts/templates/Restpassword_process/reset_email.html
    html_body = render_to_string("Restpassword_process/reset_email.html", context)
    text_body = (
        f"Hi {context['first_name']},\n\n"
        f"Reset your password (expires in {TOKEN_TTL_MINUTES} min):\n{reset_url}\n"
    )
    msg = EmailMultiAlternatives(
        subject="Reset your password",
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
    )
    msg.attach_alternative(html_body, "text/html")
    msg.send(fail_silently=False)


# ---------------------------------------------------------------------------
# ENDPOINT: POST /api/password-reset/
# PERFORMS: triggers reset email. Same response whether user exists or not.
# ---------------------------------------------------------------------------
class PasswordResetRequestAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "password_reset"

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            raw_token = _create_reset_token(user)
            log_action(request, user, "Requested password reset")
            try:
                _send_reset_email(user, raw_token)
            except Exception:
                # Don't reveal whether the account exists; just log it.
                logger.exception("Failed to send password reset email to user %s", user.pk)

        return Response(
            {"detail": "If that email is registered, a reset link has been sent."},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# ENDPOINT: POST /api/password-reset/<token>/
# PERFORMS: validates token, sets new password, kills sessions + tokens.
# ---------------------------------------------------------------------------

class PasswordResetConfirmAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "password_reset"

    def post(self, request, token):
        record = _validate_reset_token(token)
        if not record:
            return Response(
                {"detail": "Invalid or expired reset link."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = record.user
        serializer = PasswordResetConfirmSerializer(
            data=request.data, context={"user": user}
        )
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            user.set_password(serializer.validated_data["password1"])
            user.save(update_fields=["password"])

            record.used = True
            record.save(update_fields=["used"])

            # Kill sessions + auth tokens
            for s in Session.objects.filter(expire_date__gte=timezone.now()):
                if s.get_decoded().get("_auth_user_id") == str(user.pk):
                    s.delete()
            Token.objects.filter(user=user).delete()

        log_action(request, user, "Password reset completed")
        return Response(
            {"detail": "Password updated. Please log in."}, status=status.HTTP_200_OK
        )


# ===========================================================================
#  ORGANIZATIONS  (representative only)
# ===========================================================================

# ---------------------------------------------------------------------------
# ENDPOINT: GET/POST /api/organizations/
# PERFORMS: representative lists or creates their organizations.
# ---------------------------------------------------------------------------

class OrganizationListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        orgs = Organization.objects.filter(representative=request.user)
        return Response(OrganizationSerializer(orgs, many=True).data)

    def post(self, request):
        if not request.user.is_representative:
            return Response(
                {"detail": "Only representatives can create organizations."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = OrganizationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = serializer.save(representative=request.user)
        log_action(request, request.user, f"Created organization {org.name}")
        return Response(serializer.data, status=status.HTTP_201_CREATED)


# ===========================================================================
#  PROFILE
# ===========================================================================

# ---------------------------------------------------------------------------
# ENDPOINT: GET/PATCH /api/profile/
# PERFORMS: read or update the logged-in user's profile (created on demand).
# ---------------------------------------------------------------------------
class ProfileAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        return Response(UserProfileSerializer(profile, context={"request": request}).data)

    def patch(self, request):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        serializer = UserProfileSerializer(
            profile, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_action(request, request.user, "Updated profile")
        return Response(serializer.data)

#-------------------------------------------------------------------------
# AUDIT LOGS
#-------------------------------------------------------------------------


class AuditLogListView(generics.ListAPIView):
    """
    List all audit logs.

    - Admin/staff: see all logs.
    - Regular users: see only their own logs.
    """
    serializer_class = AuditLogSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['action', 'location', 'user__email']
    ordering_fields = ['timestamp', 'action']
    ordering = ['-timestamp']

    def get_queryset(self):
        user = self.request.user
        qs = AuditLog.objects.select_related('user').all()
        if not (user.is_staff or user.is_superuser):
            qs = qs.filter(user=user)

        action = self.request.query_params.get('action')
        if action:
            qs = qs.filter(action=action)
        requested_user = self.request.query_params.get('user')
        if requested_user and (user.is_staff or user.is_superuser):
            qs = qs.filter(user_id=requested_user)
        return qs


class AuditLogDetailView(generics.RetrieveAPIView):
    """
    Retrieve a single audit log.
    - Admin: any log.
    - Regular users: only their own logs.
    """
    serializer_class = AuditLogSerializer
    permission_classes = [permissions.IsAuthenticated]
    lookup_field = 'pk'

    def get_queryset(self):
        user = self.request.user
        qs = AuditLog.objects.select_related('user').all()
        if user.is_staff or user.is_superuser:
            return qs
        return qs.filter(user=user)


class AuditLogDeleteView(generics.DestroyAPIView):
    """
    Delete an audit log (admin only).
    """
    serializer_class = AuditLogSerializer
    permission_classes = [permissions.IsAdminUser]
    queryset = AuditLog.objects.all()
    lookup_field = 'pk'


class MyAuditLogListView(generics.ListAPIView):
    """
    Convenience endpoint: current user's own audit logs.
    """
    serializer_class = AuditLogSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return (
            AuditLog.objects.filter(user=self.request.user)
            .select_related('user')
            .order_by('-timestamp')
        )
