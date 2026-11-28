from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        AUDITOR = "auditor", "Auditor"
        TECHNICIAN = "technician", "Technician"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.TECHNICIAN,
    )
    token_version = models.PositiveIntegerField(default=1)
    is_demo = models.BooleanField(default=False)

    def bump_token_version(self) -> None:
        self.token_version += 1
        self.save(update_fields=["token_version"])

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"


class WarehouseLocation(models.Model):
    class LocationType(models.TextChoices):
        TRANSFER = "transfer", "Transfer Point"
        STORAGE = "storage", "Storage Location"

    COLUMNS = ("A", "B", "C", "D", "E")
    ROWS = (1, 2, 3, 4, 5)
    TRANSFER_CODE = "A1"
    TOTAL_STORAGE_LOCATIONS = 24

    code = models.CharField(max_length=2, primary_key=True)
    col = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    location_type = models.CharField(
        max_length=16,
        choices=LocationType.choices,
        default=LocationType.STORAGE,
    )

    class Meta:
        ordering = ["row", "col"]

    def __str__(self) -> str:
        return f"{self.code} ({self.location_type})"


class Pallet(models.Model):
    pallet_number = models.CharField(max_length=64, unique=True)
    barcode = models.CharField(max_length=64, db_index=True)
    item_name = models.CharField(max_length=128)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    location = models.OneToOneField(
        WarehouseLocation,
        on_delete=models.PROTECT,
        related_name="pallet",
    )
    loaded_at = models.DateTimeField(auto_now_add=True)
    loaded_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="loaded_pallets",
    )
    loaded_by_username = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        ordering = ["location__row", "location__col"]

    def __str__(self) -> str:
        return f"{self.pallet_number} @ {self.location_id}"


class Shuttle(models.Model):
    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=32, default="IDLE")
    battery_percent = models.PositiveSmallIntegerField(
        default=100,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    current_location = models.CharField(max_length=2, default="A1")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.identifier} ({self.status}, {self.battery_percent}%)"


class DailyOccupancySnapshot(models.Model):
    date = models.DateField(unique=True)
    occupied_count = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(24)]
    )
    free_count = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(24)]
    )
    total_capacity = models.PositiveSmallIntegerField(default=24)
    is_synthetic = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date"]

    def __str__(self) -> str:
        return f"{self.date}: {self.occupied_count}/{self.total_capacity}"


class MovementEvent(models.Model):
    class EventType(models.TextChoices):
        LOAD = "LOAD", "Load"
        UNLOAD = "UNLOAD", "Unload"

    event_type = models.CharField(max_length=10, choices=EventType.choices)
    pallet_number = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=128)
    quantity = models.PositiveIntegerField()
    location_code = models.CharField(max_length=2)
    performed_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="movement_events",
    )
    performed_by_username = models.CharField(max_length=150, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.event_type} {self.pallet_number} @ {self.location_code}"
