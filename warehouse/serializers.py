from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from warehouse.models import (
    DailyOccupancySnapshot,
    MovementEvent,
    Pallet,
    Shuttle,
    User,
    WarehouseLocation,
)


def issue_tokens_for_user(user: User) -> dict[str, str]:
    refresh = RefreshToken.for_user(user)
    refresh["tv"] = user.token_version
    refresh["role"] = user.role
    access = refresh.access_token
    access["tv"] = user.token_version
    access["role"] = user.role
    return {
        "access": str(access),
        "refresh": str(refresh),
    }


class UserPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined", "last_login"]
        read_only_fields = fields


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(trim_whitespace=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        username = attrs.get("username", "")
        password = attrs.get("password", "")
        user_obj = User.objects.filter(username=username).first()
        if user_obj and not user_obj.is_active:
            raise serializers.ValidationError(
                {"detail": "This user account has been disabled."}
            )
        user = authenticate(username=username, password=password)
        if not user:
            raise serializers.ValidationError(
                {"detail": "Invalid username or password."}
            )
        attrs["user"] = user
        return attrs


class PalletSerializer(serializers.ModelSerializer):
    location_code = serializers.CharField(source="location_id", read_only=True)

    class Meta:
        model = Pallet
        fields = [
            "id",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
            "location_code",
            "loaded_at",
            "loaded_by_username",
        ]


class WarehouseLocationSerializer(serializers.ModelSerializer):
    is_occupied = serializers.SerializerMethodField()
    pallet = serializers.SerializerMethodField()

    class Meta:
        model = WarehouseLocation
        fields = ["code", "col", "row", "location_type", "is_occupied", "pallet"]

    def get_is_occupied(self, obj: WarehouseLocation) -> bool:
        return hasattr(obj, "pallet") and obj.pallet is not None

    def get_pallet(self, obj: WarehouseLocation):
        pallet = getattr(obj, "pallet", None)
        if pallet is None:
            return None
        return PalletSerializer(pallet).data


class LoadPalletSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=64, trim_whitespace=True)
    barcode = serializers.CharField(max_length=64, trim_whitespace=True)
    item_name = serializers.CharField(max_length=128, trim_whitespace=True)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000)
    destination_location = serializers.CharField(max_length=4, trim_whitespace=True)

    def validate_pallet_number(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Pallet number is required.")
        return value.strip()

    def validate_barcode(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Barcode is required.")
        return value.strip()

    def validate_item_name(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Item/product name is required.")
        return value.strip()

    def validate_destination_location(self, value: str) -> str:
        return value.strip().upper()


class UnloadPalletSerializer(serializers.Serializer):
    location_code = serializers.CharField(max_length=4, trim_whitespace=True)

    def validate_location_code(self, value: str) -> str:
        return value.strip().upper()


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = [
            "identifier",
            "status",
            "battery_percent",
            "current_location",
            "updated_at",
        ]


class DailyOccupancySnapshotSerializer(serializers.ModelSerializer):
    is_live_today = serializers.SerializerMethodField()

    class Meta:
        model = DailyOccupancySnapshot
        fields = [
            "date",
            "occupied_count",
            "free_count",
            "total_capacity",
            "is_synthetic",
            "is_live_today",
        ]

    def get_is_live_today(self, obj: DailyOccupancySnapshot) -> bool:
        return not obj.is_synthetic


class MovementEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = MovementEvent
        fields = [
            "id",
            "event_type",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
            "location_code",
            "performed_by_username",
            "created_at",
        ]


class AdminCreateUserSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    role = serializers.ChoiceField(choices=User.Role.choices)

    def validate_username(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Username is required.")
        if " " in cleaned:
            raise serializers.ValidationError("Username cannot contain spaces.")
        if User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return cleaned

    def validate_password(self, value: str) -> str:
        if not value or value.strip() != value:
            raise serializers.ValidationError(
                "Password cannot be empty or have leading/trailing whitespace."
            )
        validate_password(value)
        return value


class AdminUpdateUserSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=User.Role.choices, required=False)
    is_active = serializers.BooleanField(required=False)


class AdminResetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_password(self, value: str) -> str:
        if not value or value.strip() != value:
            raise serializers.ValidationError(
                "Password cannot be empty or have leading/trailing whitespace."
            )
        validate_password(value)
        return value
