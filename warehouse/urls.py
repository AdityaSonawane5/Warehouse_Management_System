from django.urls import path

from warehouse.views import (
    AdminResetPasswordView,
    AdminUserDetailView,
    AdminUserListCreateView,
    AuditDashboardView,
    CurrentUserView,
    LoadPalletView,
    LoginView,
    RefreshTokenView,
    ShuttleStatusView,
    UnloadPalletView,
    WarehouseFloorView,
)

urlpatterns = [
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshTokenView.as_view(), name="auth-refresh"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    path("warehouse/floor/", WarehouseFloorView.as_view(), name="warehouse-floor"),
    path("warehouse/load/", LoadPalletView.as_view(), name="warehouse-load"),
    path("warehouse/unload/", UnloadPalletView.as_view(), name="warehouse-unload"),
    path("shuttle/", ShuttleStatusView.as_view(), name="shuttle-status"),
    path("audit/dashboard/", AuditDashboardView.as_view(), name="audit-dashboard"),
    path("users/", AdminUserListCreateView.as_view(), name="users-list-create"),
    path("users/<int:user_id>/", AdminUserDetailView.as_view(), name="users-detail"),
    path(
        "users/<int:user_id>/reset-password/",
        AdminResetPasswordView.as_view(),
        name="users-reset-password",
    ),
]
