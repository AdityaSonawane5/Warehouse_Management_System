from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from warehouse.models import (
    DailyOccupancySnapshot,
    MovementEvent,
    Pallet,
    Shuttle,
    User,
    WarehouseLocation,
)


class ConflictError(Exception):
    """Raised when a warehouse operation conflicts with current grid state."""


def ensure_warehouse_grid() -> None:
    """Create the 25 grid locations (A1..E5) if missing."""
    existing = set(WarehouseLocation.objects.values_list("code", flat=True))
    to_create = []
    for row in WarehouseLocation.ROWS:
        for col in WarehouseLocation.COLUMNS:
            code = f"{col}{row}"
            if code not in existing:
                loc_type = (
                    WarehouseLocation.LocationType.TRANSFER
                    if code == WarehouseLocation.TRANSFER_CODE
                    else WarehouseLocation.LocationType.STORAGE
                )
                to_create.append(
                    WarehouseLocation(
                        code=code,
                        col=col,
                        row=row,
                        location_type=loc_type,
                    )
                )
    if to_create:
        WarehouseLocation.objects.bulk_create(to_create, ignore_conflicts=True)


def sync_today_snapshot() -> DailyOccupancySnapshot:
    """Ensure today's occupancy snapshot reflects live stored pallet count."""
    today = timezone.localdate()
    occupied = Pallet.objects.count()
    total = WarehouseLocation.TOTAL_STORAGE_LOCATIONS
    free = max(0, total - occupied)
    snapshot, _ = DailyOccupancySnapshot.objects.update_or_create(
        date=today,
        defaults={
            "occupied_count": occupied,
            "free_count": free,
            "total_capacity": total,
            "is_synthetic": False,
        },
    )
    return snapshot


def ensure_seven_day_history() -> list[DailyOccupancySnapshot]:
    """Return the past 7 days (today-6..today) ensuring today is live-synced."""
    today = timezone.localdate()
    sync_today_snapshot()
    start_date = today - timedelta(days=6)
    snapshots_by_date = {
        s.date: s
        for s in DailyOccupancySnapshot.objects.filter(
            date__gte=start_date,
            date__lte=today,
        )
    }
    ordered = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        if day in snapshots_by_date:
            ordered.append(snapshots_by_date[day])
        else:
            # Fallback if a day in the middle has no record (e.g., server skipped a day)
            ordered.append(
                DailyOccupancySnapshot(
                    date=day,
                    occupied_count=0,
                    free_count=WarehouseLocation.TOTAL_STORAGE_LOCATIONS,
                    total_capacity=WarehouseLocation.TOTAL_STORAGE_LOCATIONS,
                    is_synthetic=True,
                )
            )
    return ordered


def load_pallet(
    *,
    pallet_number: str,
    barcode: str,
    item_name: str,
    quantity: int,
    destination_location: str,
    actor: User,
) -> Pallet:
    """Atomically palletize at A1 and transfer into a free storage location."""
    ensure_warehouse_grid()
    code = destination_location.strip().upper()
    cleaned_pallet_number = pallet_number.strip()
    cleaned_barcode = barcode.strip()
    cleaned_item = item_name.strip()

    with transaction.atomic():
        try:
            location = WarehouseLocation.objects.select_for_update().get(code=code)
        except WarehouseLocation.DoesNotExist as exc:
            raise ValidationError(
                {"destination_location": f"Unknown warehouse location '{code}'."}
            ) from exc

        if location.location_type == WarehouseLocation.LocationType.TRANSFER:
            raise ValidationError(
                {
                    "destination_location": (
                        "A1 is the transient transfer point and cannot store pallets."
                    )
                }
            )

        if Pallet.objects.filter(location=location).exists():
            raise ConflictError(f"Location {code} is already occupied.")

        if Pallet.objects.filter(pallet_number__iexact=cleaned_pallet_number).exists():
            raise ConflictError(
                f"Pallet number '{cleaned_pallet_number}' is already in warehouse stock."
            )

        try:
            pallet = Pallet.objects.create(
                pallet_number=cleaned_pallet_number,
                barcode=cleaned_barcode,
                item_name=cleaned_item,
                quantity=quantity,
                location=location,
                loaded_by=actor,
                loaded_by_username=actor.username,
            )
        except IntegrityError as exc:
            raise ConflictError(
                "Location or pallet number conflicted with a concurrent update."
            ) from exc

        MovementEvent.objects.create(
            event_type=MovementEvent.EventType.LOAD,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
            location_code=location.code,
            performed_by=actor,
            performed_by_username=actor.username,
        )

        # Shuttle completes the immediate transfer and remains ready at A1
        Shuttle.objects.filter(identifier="SHUTTLE-01").update(
            current_location=WarehouseLocation.TRANSFER_CODE,
            updated_at=timezone.now(),
        )
        sync_today_snapshot()
        return pallet


def unload_pallet(*, location_code: str, actor: User) -> dict:
    """Atomically return a pallet from storage to A1 and remove from active stock."""
    ensure_warehouse_grid()
    code = location_code.strip().upper()

    with transaction.atomic():
        try:
            location = WarehouseLocation.objects.select_for_update().get(code=code)
        except WarehouseLocation.DoesNotExist as exc:
            raise ValidationError(
                {"location_code": f"Unknown warehouse location '{code}'."}
            ) from exc

        if location.location_type == WarehouseLocation.LocationType.TRANSFER:
            raise ValidationError(
                {
                    "location_code": (
                        "A1 is the transient transfer point and does not hold stored pallets."
                    )
                }
            )

        try:
            pallet = Pallet.objects.select_for_update().get(location=location)
        except Pallet.DoesNotExist as exc:
            raise ConflictError(f"Location {code} is already free.") from exc

        snapshot = {
            "pallet_number": pallet.pallet_number,
            "barcode": pallet.barcode,
            "item_name": pallet.item_name,
            "quantity": pallet.quantity,
            "location_code": location.code,
        }

        MovementEvent.objects.create(
            event_type=MovementEvent.EventType.UNLOAD,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
            location_code=location.code,
            performed_by=actor,
            performed_by_username=actor.username,
        )

        pallet.delete()

        Shuttle.objects.filter(identifier="SHUTTLE-01").update(
            current_location=WarehouseLocation.TRANSFER_CODE,
            updated_at=timezone.now(),
        )
        sync_today_snapshot()
        return snapshot
