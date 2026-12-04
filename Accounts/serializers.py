"""
serializers.py
==============
PERFORMS: validates input/output for every API endpoint.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import (
    Organization, OrganizationMember, UserProfile,AuditLog
)

User = get_user_model()


# ---------------------------------------------------------------------------
# SERIALIZER: LoginSerializer
# PERFORMS: validates email + password on login.
# ---------------------------------------------------------------------------
class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)


# ---------------------------------------------------------------------------
# SERIALIZER: UserSerializer
# PERFORMS: read-only user representation returned in responses.
# ---------------------------------------------------------------------------
class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "id", "username", "email", "first_name", "last_name",
            "phone", "is_representative",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# SERIALIZER: OrganizationSerializer
# PERFORMS: reads/writes an Organization (representative is set automatically).
# ---------------------------------------------------------------------------

class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ("id", "name", "address", "phone", "email", "location", "representative")
        read_only_fields = ("representative",)

    def validate_email(self, value):
        qs = Organization.objects.filter(email__iexact=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("An organization with this email already exists.")
        return value.lower()


# ---------------------------------------------------------------------------
# SERIALIZER: RegisterMemberSerializer
# PERFORMS: validates member creation done by a representative.
#           Checks: email uniqueness, password length, org ownership.
# ---------------------------------------------------------------------------
class RegisterMemberSerializer(serializers.Serializer):
    organization = serializers.IntegerField()
    email = serializers.EmailField()
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8)

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value.lower()

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        request = self.context["request"]
        try:
            org = Organization.objects.get(
                id=attrs["organization"], representative=request.user
            )
        except Organization.DoesNotExist:
            raise serializers.ValidationError(
                {"organization": "Organization not found or you are not its representative."}
            )
        attrs["_org"] = org
        return attrs


# ---------------------------------------------------------------------------
# SERIALIZER: PasswordResetRequestSerializer
# PERFORMS: validates the email used for forgot-password.
# ---------------------------------------------------------------------------

class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


# ---------------------------------------------------------------------------
# SERIALIZER: PasswordResetConfirmSerializer
# PERFORMS: validates new password + confirmation on reset.
# ---------------------------------------------------------------------------

class PasswordResetConfirmSerializer(serializers.Serializer):
    password1 = serializers.CharField(write_only=True, min_length=8)
    password2 = serializers.CharField(write_only=True)

    def validate(self, attrs):
        if attrs["password1"] != attrs["password2"]:
            raise serializers.ValidationError({"password2": "Passwords do not match."})
        validate_password(attrs["password1"], user=self.context.get("user"))
        return attrs


# ---------------------------------------------------------------------------
# SERIALIZER: UserProfileSerializer
# PERFORMS: read/write user profile data.
# ---------------------------------------------------------------------------
class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = ("id", "profile_picture", "date_of_birth", "address")

#----------------------------------------------------------------------------
#SERIALIZER: AuditLogSerializer
#PERFORMS: read-only representation of audit logs.
#----------------------------------------------------------------------------



class AuditLogSerializer(serializers.ModelSerializer):
    """
    Serializer for AuditLog model.
    Read-only: audit logs should not be manually created/updated via API.
    """
    user_email = serializers.EmailField(source='user.email', read_only=True)
    user_id = serializers.IntegerField(source='user.id', read_only=True)

    class Meta:
        model = AuditLog
        fields = [
            'id',
            'user_id',
            'user_email',
            'action',
            'timestamp',
            'ip_address',
            'location',
        ]
        read_only_fields = fields


class AuditLogCreateSerializer(serializers.ModelSerializer):
    """
    Optional serializer used internally (e.g., middleware/signals)
    to create an audit log entry programmatically.
    """
    class Meta:
        model = AuditLog
        fields = ['user', 'action', 'ip_address', 'location']

    def validate_action(self, value):
        if not value or not value.strip():
            raise serializers.ValidationError("Action cannot be empty.")
        return value.strip()