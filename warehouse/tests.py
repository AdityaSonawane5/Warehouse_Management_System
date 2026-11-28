import os
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from rest_framework.test import APIClient

from warehouse.models import (
    DailyOccupancySnapshot,
    MovementEvent,
    Pallet,
    Shuttle,
    User,
    WarehouseLocation,
)
from warehouse.services import ensure_warehouse_grid


class WarehouseApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        ensure_warehouse_grid()
        Shuttle.objects.get_or_create(
            identifier="SHUTTLE-01",
            defaults={"status": "IDLE", "battery_percent": 87, "current_location": "A1"},
        )
        self.admin = User.objects.create_user(
            username="admin_u", password="TestPassword123!", role=User.Role.ADMIN
        )
        self.auditor = User.objects.create_user(
            username="auditor_u", password="TestPassword123!", role=User.Role.AUDITOR
        )
        self.tech = User.objects.create_user(
            username="tech_u", password="TestPassword123!", role=User.Role.TECHNICIAN
        )

    def _login(self, username: str, password: str = "TestPassword123!") -> str:
        resp = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        return resp.data["access"]

    def test_health_endpoint_is_public(self):
        resp = self.client.get("/health/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["status"], "ok")

    def test_floor_requires_authentication(self):
        resp = self.client.get("/api/warehouse/floor/")
        self.assertEqual(resp.status_code, 401)

    def test_floor_has_25_locations_with_a1_transfer(self):
        token = self._login("auditor_u")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        resp = self.client.get("/api/warehouse/floor/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["locations"]), 25)
        self.assertEqual(resp.data["summary"]["total_storage"], 24)
        a1 = next(loc for loc in resp.data["locations"] if loc["code"] == "A1")
        self.assertEqual(a1["location_type"], "transfer")

    def test_role_permissions_enforced_on_backend(self):
        # Auditor cannot load, unload, or manage users, but can view audit dashboard
        auditor_token = self._login("auditor_u")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {auditor_token}")
        self.assertEqual(self.client.get("/api/audit/dashboard/").status_code, 200)
        self.assertEqual(self.client.get("/api/users/").status_code, 403)
        self.assertEqual(
            self.client.post(
                "/api/warehouse/load/",
                {
                    "pallet_number": "P-1",
                    "barcode": "B-1",
                    "item_name": "Item",
                    "quantity": 5,
                    "destination_location": "B2",
                },
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/warehouse/unload/", {"location_code": "B2"}, format="json"
            ).status_code,
            403,
        )

        # Technician cannot view audit dashboard or manage users
        tech_token = self._login("tech_u")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tech_token}")
        self.assertEqual(self.client.get("/api/audit/dashboard/").status_code, 403)
        self.assertEqual(self.client.get("/api/users/").status_code, 403)
        self.assertEqual(self.client.get("/api/shuttle/").status_code, 200)

    def test_load_and_unload_workflow_and_validation(self):
        tech_token = self._login("tech_u")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tech_token}")

        # Cannot load into A1 transfer point
        bad_a1 = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-900",
                "barcode": "BC-900",
                "item_name": "Test Gear",
                "quantity": 10,
                "destination_location": "A1",
            },
            format="json",
        )
        self.assertEqual(bad_a1.status_code, 400)

        # Cannot load with quantity 0
        bad_qty = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-900",
                "barcode": "BC-900",
                "item_name": "Test Gear",
                "quantity": 0,
                "destination_location": "B2",
            },
            format="json",
        )
        self.assertEqual(bad_qty.status_code, 400)

        # Valid load into B2
        ok_load = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-901",
                "barcode": "BC-901",
                "item_name": "Precision Pump",
                "quantity": 12,
                "destination_location": "b2",
            },
            format="json",
        )
        self.assertEqual(ok_load.status_code, 201)
        self.assertEqual(ok_load.data["floor"]["summary"]["occupied_count"], 1)
        self.assertEqual(ok_load.data["floor"]["summary"]["free_count"], 23)

        # Conflict on occupied location B2
        dup_loc = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-902",
                "barcode": "BC-902",
                "item_name": "Another Item",
                "quantity": 4,
                "destination_location": "B2",
            },
            format="json",
        )
        self.assertEqual(dup_loc.status_code, 409)

        # Conflict on duplicate pallet number
        dup_pallet = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-901",
                "barcode": "BC-903",
                "item_name": "Another Item",
                "quantity": 4,
                "destination_location": "C3",
            },
            format="json",
        )
        self.assertEqual(dup_pallet.status_code, 409)

        # Unload B2
        ok_unload = self.client.post(
            "/api/warehouse/unload/", {"location_code": "B2"}, format="json"
        )
        self.assertEqual(ok_unload.status_code, 200)
        self.assertEqual(ok_unload.data["floor"]["summary"]["occupied_count"], 0)
        self.assertEqual(Pallet.objects.count(), 0)
        self.assertEqual(MovementEvent.objects.count(), 2)

        # Unloading empty B2 returns conflict
        empty_unload = self.client.post(
            "/api/warehouse/unload/", {"location_code": "B2"}, format="json"
        )
        self.assertEqual(empty_unload.status_code, 409)

    def test_admin_user_lifecycle_revokes_existing_tokens(self):
        admin_token = self._login("admin_u")
        tech_token = self._login("tech_u")

        # Admin creates a new auditor
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_token}")
        create_resp = self.client.post(
            "/api/users/",
            {
                "username": "new_auditor",
                "password": "StrongPassword99!",
                "role": "auditor",
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, 201)
        new_id = create_resp.data["user"]["id"]

        # Admin resets tech password -> old tech token is immediately revoked
        reset_resp = self.client.post(
            f"/api/users/{self.tech.id}/reset-password/",
            {"password": "NewTechPassword99!"},
            format="json",
        )
        self.assertEqual(reset_resp.status_code, 200)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tech_token}")
        self.assertEqual(self.client.get("/api/warehouse/floor/").status_code, 401)

        # Admin deletes new_auditor
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_token}")
        del_resp = self.client.delete(f"/api/users/{new_id}/")
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(User.objects.filter(pk=new_id).exists())

        # Admin cannot delete self
        self.assertEqual(
            self.client.delete(f"/api/users/{self.admin.id}/").status_code, 400
        )

    def test_seed_demo_is_idempotent_and_preserves_non_demo_data(self):
        env_vars = {
            "EVAL_ADMIN_USERNAME": "demo_admin",
            "EVAL_ADMIN_PASSWORD": "AdminEvalPassword123!",
            "EVAL_AUDITOR_USERNAME": "demo_auditor",
            "EVAL_AUDITOR_PASSWORD": "AuditorEvalPassword123!",
            "EVAL_TECHNICIAN_USERNAME": "demo_technician",
            "EVAL_TECHNICIAN_PASSWORD": "TechEvalPassword123!",
        }
        with patch.dict(os.environ, env_vars):
            call_command("seed_demo")
            first_pallet_count = Pallet.objects.count()
            first_snapshot_count = DailyOccupancySnapshot.objects.count()
            self.assertEqual(first_pallet_count, 8)
            self.assertEqual(first_snapshot_count, 7)

            # Create a custom non-demo user and a custom pallet
            User.objects.create_user(
                username="custom_ops", password="CustomPassword123!", role=User.Role.TECHNICIAN
            )
            b4 = WarehouseLocation.objects.get(code="B4")
            Pallet.objects.create(
                pallet_number="PLT-CUSTOM",
                barcode="BC-CUSTOM",
                item_name="Custom Crate",
                quantity=5,
                location=b4,
            )

            # Re-run seed_demo
            call_command("seed_demo")
            self.assertTrue(User.objects.filter(username="custom_ops").exists())
            self.assertTrue(Pallet.objects.filter(pallet_number="PLT-CUSTOM").exists())
            self.assertEqual(User.objects.filter(username="demo_admin").count(), 1)
            self.assertEqual(DailyOccupancySnapshot.objects.count(), 7)

    def test_seed_demo_fails_clearly_when_eval_env_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(CommandError):
                call_command("seed_demo")
