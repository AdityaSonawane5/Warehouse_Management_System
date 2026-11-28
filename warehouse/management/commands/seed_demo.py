from datetime import timedelta
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from warehouse.models import (
    DailyOccupancySnapshot,
    MovementEvent,
    Pallet,
    Shuttle,
    User,
    WarehouseLocation,
)
from warehouse.services import ensure_warehouse_grid, sync_today_snapshot

SYNTHETIC_PALLETS = [
    ("B1", "PLT-1001", "BC-900101", "Industrial Bearings 6205", 24),
    ("C1", "PLT-1002", "BC-900102", "Copper Busbar 10mm", 40),
    ("E1", "PLT-1003", "BC-900103", "Hydraulic Valve Kit", 12),
    ("A2", "PLT-1004", "BC-900104", "Servo Motor 400W", 8),
    ("D2", "PLT-1005", "BC-900105", "Aluminum Extrusion 2m", 30),
    ("B3", "PLT-1006", "BC-900106", "Packaging Film Roll", 50),
    ("C4", "PLT-1007", "BC-900107", "PLC Control Module", 15),
    ("E5", "PLT-1008", "BC-900108", "Safety Light Curtain", 6),
]

# Reproducible 6-day historical end-of-day occupancy counts (out of 24 storage slots)
SAMPLE_HISTORY_OCCUPIED = [11, 13, 14, 12, 16, 15]

REQUIRED_EVAL_ENV_VARS = [
    ("EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", User.Role.ADMIN),
    ("EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", User.Role.AUDITOR),
    ("EVAL_TECHNICIAN_USERNAME", "EVAL_TECHNICIAN_PASSWORD", User.Role.TECHNICIAN),
]


class Command(BaseCommand):
    help = (
        "Idempotently seed demo accounts from EVAL_* environment variables, "
        "initialize the 5x5 warehouse grid, shuttle record, and sample stock/history."
    )

    def handle(self, *args, **options):
        missing = []
        accounts_to_seed = []
        for user_var, pass_var, role in REQUIRED_EVAL_ENV_VARS:
            username = os.environ.get(user_var, "").strip()
            password = os.environ.get(pass_var, "")
            if not username:
                missing.append(user_var)
            if not password:
                missing.append(pass_var)
            accounts_to_seed.append((username, password, role))

        if missing:
            raise CommandError(
                "Missing required environment variable(s) for seed_demo: "
                + ", ".join(missing)
            )

        with transaction.atomic():
            seeded_users = {}
            for username, password, role in accounts_to_seed:
                user, created = User.objects.get_or_create(
                    username=username,
                    defaults={
                        "role": role,
                        "is_active": True,
                        "is_demo": True,
                    },
                )
                user.role = role
                user.is_active = True
                user.is_demo = True
                user.set_password(password)
                if not created:
                    user.token_version += 1
                user.save()
                seeded_users[role] = user
                action = "Created" if created else "Updated"
                self.stdout.write(f"{action} demo user '{username}' with role '{role}'.")

            ensure_warehouse_grid()

            shuttle, shuttle_created = Shuttle.objects.get_or_create(
                identifier="SHUTTLE-01",
                defaults={
                    "status": "IDLE",
                    "battery_percent": 87,
                    "current_location": WarehouseLocation.TRANSFER_CODE,
                },
            )
            if shuttle_created:
                self.stdout.write(f"Created shuttle '{shuttle.identifier}'.")

            # Seed initial synthetic pallets only on an empty warehouse history
            # so repeated setup never destroys existing or user-created stock.
            if not Pallet.objects.exists() and not MovementEvent.objects.exists():
                tech_user = seeded_users[User.Role.TECHNICIAN]
                locations_by_code = {
                    loc.code: loc for loc in WarehouseLocation.objects.all()
                }
                for code, pallet_no, barcode, item_name, qty in SYNTHETIC_PALLETS:
                    loc = locations_by_code[code]
                    Pallet.objects.create(
                        pallet_number=pallet_no,
                        barcode=barcode,
                        item_name=item_name,
                        quantity=qty,
                        location=loc,
                        loaded_by=tech_user,
                        loaded_by_username=tech_user.username,
                    )
                    MovementEvent.objects.create(
                        event_type=MovementEvent.EventType.LOAD,
                        pallet_number=pallet_no,
                        barcode=barcode,
                        item_name=item_name,
                        quantity=qty,
                        location_code=code,
                        performed_by=tech_user,
                        performed_by_username=tech_user.username,
                    )
                self.stdout.write(
                    f"Seeded {len(SYNTHETIC_PALLETS)} synthetic pallets into storage."
                )

            today = timezone.localdate()
            total_capacity = WarehouseLocation.TOTAL_STORAGE_LOCATIONS
            for idx, occupied in enumerate(SAMPLE_HISTORY_OCCUPIED):
                days_ago = 6 - idx
                day = today - timedelta(days=days_ago)
                DailyOccupancySnapshot.objects.get_or_create(
                    date=day,
                    defaults={
                        "occupied_count": occupied,
                        "free_count": total_capacity - occupied,
                        "total_capacity": total_capacity,
                        "is_synthetic": True,
                    },
                )

            today_snapshot = sync_today_snapshot()
            self.stdout.write(
                f"Synced today's occupancy snapshot ({today_snapshot.date}): "
                f"{today_snapshot.occupied_count}/{today_snapshot.total_capacity} occupied."
            )
