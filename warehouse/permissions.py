from rest_framework.permissions import BasePermission

from warehouse.models import User


class IsAdminRole(BasePermission):
    message = "Administrator role required."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.ADMIN
        )


class IsTechnicianOrAdmin(BasePermission):
    message = "Technician or Administrator role required for stock operations."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in (User.Role.TECHNICIAN, User.Role.ADMIN)
        )


class IsAuditorOrAdmin(BasePermission):
    message = "Auditor or Administrator role required."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in (User.Role.AUDITOR, User.Role.ADMIN)
        )
