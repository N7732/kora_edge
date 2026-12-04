from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    email = models.EmailField(unique=True, blank=False, null=False)
    phone = models.CharField(max_length=15, blank=True, null=True)
    is_representative = models.BooleanField(
        default=False,
        help_text="Representatives can create organizations and register members.",
    )

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.email})"


class Organization(models.Model):
    name = models.CharField(max_length=255)
    address = models.TextField()
    phone = models.CharField(max_length=15)
    email = models.EmailField(unique=True)
    location = models.TextField()

    representative = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="represented_organizations",
    )

    def __str__(self):
        return self.name


class OrganizationMember(models.Model):
    """Links a (non-representative) user to an organization."""
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"], name="unique_org_member"
            )
        ]

    def __str__(self):
        return f"{self.user.email} @ {self.organization.name}"


class PasswordResetToken(models.Model):
    """Stores hashed reset tokens with expiry + single-use flag."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    token_hash = models.CharField(max_length=64, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)

    def __str__(self):
        return f"Reset token for {self.user.email} (used={self.used})"


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    profile_picture = models.ImageField(upload_to='profile_pictures/', blank=True, null=True)
    date_of_birth = models.DateField(blank=True, null=True)
    address = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Profile of {self.user.username}"


class AuditLog(models.Model):
    """Logs user actions for auditing purposes."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    action = models.CharField(max_length=255)
    timestamp = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    location = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"{self.timestamp} - {self.user.email} - {self.action}"



#Class System Health Check
class SystemHealthCheck(models.Model):
    """Stores system health check information."""
    status = models.CharField(max_length=50)
    checked_at = models.DateTimeField(auto_now_add=True)
    details = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Health Check at {self.checked_at}: {self.status}"
