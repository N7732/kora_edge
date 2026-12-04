from django.urls import path
from . import views
from .views import (
    AuditLogListView,
    AuditLogDetailView,
    AuditLogDeleteView,
    MyAuditLogListView,
)

urlpatterns = [
    # Auth
    path("api/login/", views.LoginAPIView.as_view(), name="login"),
    path("api/logout/", views.LogoutAPIView.as_view(), name="logout"),
    path("api/me/", views.MeAPIView.as_view(), name="me"),

    # Dashboard
    path("api/dashboard/", views.DashboardAPIView.as_view(), name="dashboard"),

    # Profile
    path("api/profile/", views.ProfileAPIView.as_view(), name="profile"),

    # Organizations (representative only)
    path("api/organizations/", views.OrganizationListCreateAPIView.as_view(), name="organizations"),

    # Members (representative only)
    path("api/members/register/", views.RegisterMemberAPIView.as_view(), name="register-member"),

    # Password reset
    path("api/password-reset/", views.PasswordResetRequestAPIView.as_view(), name="password-reset-request"),
    path("api/password-reset/<str:token>/", views.PasswordResetConfirmAPIView.as_view(), name="password-reset-confirm"),

    # Audit Logs
    
    # GET /api/audit-logs/            -> list (filtered for regular users)
    path('api/audit-logs/', AuditLogListView.as_view(), name='audit-log-list'),

    # GET /api/audit-logs/<pk>/       -> detail
    path('api/audit-logs/<int:pk>/', AuditLogDetailView.as_view(), name='audit-log-detail'),

    # DELETE /api/audit-logs/<pk>/    -> admin only
    path('api/audit-logs/<int:pk>/delete/', AuditLogDeleteView.as_view(), name='audit-log-delete'),

    # GET /api/audit-logs/me/         -> current user's logs
    path('api/audit-logs/me/', MyAuditLogListView.as_view(), name='my-audit-logs'),
]

