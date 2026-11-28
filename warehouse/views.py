from django.db import connection
from django.db.models import Sum
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from warehouse.models import (
    MovementEvent,
    Pallet,
    Shuttle,
    User,
    WarehouseLocation,
)
from warehouse.permissions import IsAdminRole, IsAuditorOrAdmin, IsTechnicianOrAdmin
from warehouse.serializers import (
    AdminCreateUserSerializer,
    AdminResetPasswordSerializer,
    AdminUpdateUserSerializer,
    DailyOccupancySnapshotSerializer,
    LoadPalletSerializer,
    LoginSerializer,
    MovementEventSerializer,
    PalletSerializer,
    ShuttleSerializer,
    UnloadPalletSerializer,
    UserPublicSerializer,
    WarehouseLocationSerializer,
    issue_tokens_for_user,
)
from warehouse.services import (
    ConflictError,
    ensure_seven_day_history,
    ensure_warehouse_grid,
    load_pallet,
    unload_pallet,
)


def _build_floor_payload() -> dict:
    ensure_warehouse_grid()
    locations = list(
        WarehouseLocation.objects.select_related("pallet").order_by("row", "col")
    )
    occupied_count = sum(
        1
        for loc in locations
        if loc.location_type == WarehouseLocation.LocationType.STORAGE
        and getattr(loc, "pallet", None) is not None
    )
    total_storage = WarehouseLocation.TOTAL_STORAGE_LOCATIONS
    free_count = total_storage - occupied_count
    return {
        "locations": WarehouseLocationSerializer(locations, many=True).data,
        "summary": {
            "total_storage": total_storage,
            "occupied_count": occupied_count,
            "free_count": free_count,
            "transfer_point": WarehouseLocation.TRANSFER_CODE,
        },
        "server_time": timezone.now().isoformat(),
    }


class HealthCheckView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return Response({"status": "ok", "database": "ok"}, status=status.HTTP_200_OK)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        tokens = issue_tokens_for_user(user)
        return Response(
            {
                **tokens,
                "user": UserPublicSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )


class RefreshTokenView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        refresh_raw = request.data.get("refresh")
        if not refresh_raw:
            return Response(
                {"detail": "Refresh token is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            token = RefreshToken(refresh_raw)
            user_id = token.get("user_id")
            user = User.objects.get(pk=user_id)
        except (TokenError, User.DoesNotExist):
            return Response(
                {"detail": "Invalid or expired refresh token."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active or token.get("tv") != user.token_version:
            return Response(
                {"detail": "Session is no longer valid."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        access = token.access_token
        access["tv"] = user.token_version
        access["role"] = user.role
        return Response({"access": str(access)}, status=status.HTTP_200_OK)


class CurrentUserView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserPublicSerializer(request.user).data)


class WarehouseFloorView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(_build_floor_payload())


class LoadPalletView(APIView):
    permission_classes = [IsAuthenticated, IsTechnicianOrAdmin]

    def post(self, request):
        serializer = LoadPalletSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            pallet = load_pallet(
                pallet_number=data["pallet_number"],
                barcode=data["barcode"],
                item_name=data["item_name"],
                quantity=data["quantity"],
                destination_location=data["destination_location"],
                actor=request.user,
            )
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

        return Response(
            {
                "message": f"Pallet {pallet.pallet_number} palletized at A1 and transferred to {pallet.location_id}.",
                "pallet": PalletSerializer(pallet).data,
                "floor": _build_floor_payload(),
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadPalletView(APIView):
    permission_classes = [IsAuthenticated, IsTechnicianOrAdmin]

    def post(self, request):
        serializer = UnloadPalletSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code = serializer.validated_data["location_code"]
        try:
            unloaded = unload_pallet(location_code=code, actor=request.user)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

        return Response(
            {
                "message": f"Pallet {unloaded['pallet_number']} returned from {code} to A1 and removed from stock.",
                "unloaded": unloaded,
                "floor": _build_floor_payload(),
            },
            status=status.HTTP_200_OK,
        )


class ShuttleStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        shuttle, _ = Shuttle.objects.get_or_create(
            identifier="SHUTTLE-01",
            defaults={
                "status": "IDLE",
                "battery_percent": 87,
                "current_location": WarehouseLocation.TRANSFER_CODE,
            },
        )
        return Response(ShuttleSerializer(shuttle).data)


class AuditDashboardView(APIView):
    permission_classes = [IsAuthenticated, IsAuditorOrAdmin]

    def get(self, request):
        ensure_warehouse_grid()
        total_storage = WarehouseLocation.TOTAL_STORAGE_LOCATIONS
        active_pallets = list(
            Pallet.objects.select_related("location").order_by(
                "location__row", "location__col"
            )
        )
        occupied_count = len(active_pallets)
        free_count = total_storage - occupied_count
        utilization_percent = round((occupied_count / total_storage) * 100, 1)
        total_units = Pallet.objects.aggregate(total=Sum("quantity"))["total"] or 0

        history = ensure_seven_day_history()
        recent_movements = MovementEvent.objects.all()[:25]

        return Response(
            {
                "summary": {
                    "total_storage": total_storage,
                    "occupied_count": occupied_count,
                    "free_count": free_count,
                    "utilization_percent": utilization_percent,
                    "total_units": total_units,
                },
                "history": DailyOccupancySnapshotSerializer(history, many=True).data,
                "history_definition": (
                    "Each daily entry represents end-of-day storage occupancy across the 24 storage slots "
                    "(occupied + free = 24). Past 6 days are seeded sample snapshots; today reflects live current stock."
                ),
                "active_pallets": PalletSerializer(active_pallets, many=True).data,
                "recent_movements": MovementEventSerializer(
                    recent_movements, many=True
                ).data,
            }
        )


class AdminUserListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    def get(self, request):
        users = User.objects.order_by("username")
        return Response({"users": UserPublicSerializer(users, many=True).data})

    def post(self, request):
        serializer = AdminCreateUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = User.objects.create_user(
            username=data["username"],
            password=data["password"],
            role=data["role"],
            is_active=True,
        )
        return Response(
            {"user": UserPublicSerializer(user).data},
            status=status.HTTP_201_CREATED,
        )


class AdminUserDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    def patch(self, request, user_id: int):
        try:
            target = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = AdminUpdateUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        new_role = data.get("role", target.role)
        new_active = data.get("is_active", target.is_active)

        if target.pk == request.user.pk:
            if new_active is False:
                return Response(
                    {"detail": "You cannot deactivate your own active admin account."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if new_role != User.Role.ADMIN:
                return Response(
                    {"detail": "You cannot remove your own admin role."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Ensure at least one active admin remains in the system.
        is_losing_admin_power = target.role == User.Role.ADMIN and (
            new_role != User.Role.ADMIN or not new_active
        )
        if is_losing_admin_power:
            other_active_admins = (
                User.objects.filter(role=User.Role.ADMIN, is_active=True)
                .exclude(pk=target.pk)
                .count()
            )
            if other_active_admins == 0:
                return Response(
                    {"detail": "Cannot remove or disable the last active administrator."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        changed = False
        if "role" in data and target.role != new_role:
            target.role = new_role
            changed = True
        if "is_active" in data and target.is_active != new_active:
            target.is_active = new_active
            changed = True

        if changed:
            target.token_version += 1
            target.save(update_fields=["role", "is_active", "token_version"])

        return Response({"user": UserPublicSerializer(target).data})

    def delete(self, request, user_id: int):
        try:
            target = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if target.pk == request.user.pk:
            return Response(
                {"detail": "You cannot delete your own account."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if target.role == User.Role.ADMIN and target.is_active:
            other_active_admins = (
                User.objects.filter(role=User.Role.ADMIN, is_active=True)
                .exclude(pk=target.pk)
                .count()
            )
            if other_active_admins == 0:
                return Response(
                    {"detail": "Cannot remove the last active administrator."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        username = target.username
        target.delete()
        return Response(
            {"message": f"User '{username}' access removed."},
            status=status.HTTP_200_OK,
        )


class AdminResetPasswordView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    def post(self, request, user_id: int):
        try:
            target = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = AdminResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target.set_password(serializer.validated_data["password"])
        target.token_version += 1
        target.save(update_fields=["password", "token_version"])
        return Response(
            {
                "message": f"Password updated for '{target.username}'. Existing sessions invalidated.",
                "user": UserPublicSerializer(target).data,
            }
        )
