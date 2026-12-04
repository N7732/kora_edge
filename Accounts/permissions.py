from rest_framework import permissions


class IsOwnerOrAdmin(permissions.BasePermission):
    """
    Allows access only to the owner of the log or staff users.
    """
    def has_object_permission(self, request, view, obj):
        if request.user and request.user.is_authenticated:
            return request.user.is_staff or obj.user == request.user
        return False
