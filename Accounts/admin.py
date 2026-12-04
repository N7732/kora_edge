from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import (
    User, Organization, OrganizationMember, PasswordResetToken, UserProfile,
    AuditLog, SystemHealthCheck,
)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "first_name", "last_name", "is_representative", "is_staff")
    list_filter = BaseUserAdmin.list_filter + ("is_representative",)
    fieldsets = BaseUserAdmin.fieldsets + (
        ("KORA Edge", {"fields": ("phone", "is_representative")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("KORA Edge", {"fields": ("email", "phone", "is_representative")}),
    )


class OrganizationMemberInline(admin.TabularInline):
    model = OrganizationMember
    extra = 0


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "phone", "representative")
    search_fields = ("name", "email")
    inlines = [OrganizationMemberInline]


@admin.register(OrganizationMember)
class OrganizationMemberAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "joined_at")


@admin.register(PasswordResetToken)
class PasswordResetTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "created_at", "expires_at", "used")
    readonly_fields = ("token_hash",)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "date_of_birth")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "user", "action", "ip_address")
    list_filter = ("timestamp",)
    search_fields = ("action", "user__email")
    readonly_fields = ("user", "action", "timestamp", "ip_address", "location")


@admin.register(SystemHealthCheck)
class SystemHealthCheckAdmin(admin.ModelAdmin):
    list_display = ("checked_at", "status")
    list_filter = ("status",)
