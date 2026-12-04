import os
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.db import IntegrityError
from django.test import TestCase

from .models import User


class BootstrapAdminTests(TestCase):
    email = "operator@example.test"
    password = "synthetic bootstrap password 74!"

    def bootstrap(self, **environment):
        output = StringIO()
        with patch.dict(os.environ, environment, clear=True):
            call_command("bootstrap_admin", stdout=output)
        self.assertNotIn(self.password, output.getvalue())
        self.assertNotIn(self.email, output.getvalue())
        return output.getvalue()

    def test_creates_first_administrator_with_a_hashed_password_and_is_idempotent(self):
        self.bootstrap(BOOTSTRAP_ADMIN_EMAIL=f"  {self.email.upper()}  ", BOOTSTRAP_ADMIN_PASSWORD=self.password)
        admin = User.objects.get(email=self.email)
        self.assertTrue(admin.is_active and admin.is_admin_role and admin.is_staff and admin.is_superuser)
        self.assertNotEqual(admin.password, self.password)
        self.assertTrue(admin.check_password(self.password))
        original = admin.password
        self.assertIn("already exists", self.bootstrap(
            BOOTSTRAP_ADMIN_EMAIL=self.email, BOOTSTRAP_ADMIN_PASSWORD="synthetic different password 64!",
        ))
        admin.refresh_from_db()
        self.assertEqual(admin.password, original)
        self.assertEqual(User.objects.count(), 1)
        self.assertIn("skipped", self.bootstrap())

    def test_no_configuration_is_a_noop(self):
        with self.assertNumQueries(0):
            self.assertIn("skipped", self.bootstrap())

    def test_partial_blank_and_invalid_configuration_is_rejected(self):
        for environment in (
            {"BOOTSTRAP_ADMIN_EMAIL": self.email},
            {"BOOTSTRAP_ADMIN_PASSWORD": self.password},
            {"BOOTSTRAP_ADMIN_EMAIL": self.email, "BOOTSTRAP_ADMIN_PASSWORD": " "},
            {"BOOTSTRAP_ADMIN_EMAIL": "", "BOOTSTRAP_ADMIN_PASSWORD": ""},
            {"BOOTSTRAP_ADMIN_EMAIL": "invalid-email", "BOOTSTRAP_ADMIN_PASSWORD": self.password},
        ):
            with self.assertRaises(CommandError):
                self.bootstrap(**environment)
        self.assertFalse(User.objects.exists())

    def test_password_validators_reject_weak_password(self):
        with self.assertRaisesRegex(CommandError, "password requirements"):
            self.bootstrap(BOOTSTRAP_ADMIN_EMAIL=self.email, BOOTSTRAP_ADMIN_PASSWORD="short")
        self.assertFalse(User.objects.exists())

    def test_case_insensitive_collision_does_not_promote_or_reset_student(self):
        student = User.objects.create_user(self.email, password="original synthetic password")
        original = student.password
        with self.assertRaisesRegex(CommandError, "incompatible account"):
            self.bootstrap(BOOTSTRAP_ADMIN_EMAIL=self.email.upper(), BOOTSTRAP_ADMIN_PASSWORD=self.password)
        student.refresh_from_db()
        self.assertTrue(student.is_student)
        self.assertFalse(student.is_staff or student.is_superuser)
        self.assertEqual(student.password, original)
        self.assertEqual(User.objects.count(), 1)

    def test_does_not_reactivate_or_reset_inactive_administrator(self):
        admin = User.objects.create_superuser(self.email, password="original synthetic password", is_active=False)
        original = admin.password
        with self.assertRaisesRegex(CommandError, "incompatible account"):
            self.bootstrap(BOOTSTRAP_ADMIN_EMAIL=self.email, BOOTSTRAP_ADMIN_PASSWORD=self.password)
        admin.refresh_from_db()
        self.assertFalse(admin.is_active)
        self.assertEqual(admin.password, original)

    def test_does_not_create_another_superuser(self):
        User.objects.create_superuser("other@example.test", password=self.password)
        with self.assertRaisesRegex(CommandError, "already exists"):
            self.bootstrap(BOOTSTRAP_ADMIN_EMAIL=self.email, BOOTSTRAP_ADMIN_PASSWORD=self.password)
        self.assertEqual(User.objects.count(), 1)

    def test_uniqueness_race_fails_without_exposing_database_details(self):
        with patch.object(User.objects, "create_superuser", side_effect=IntegrityError(self.email)):
            with self.assertRaisesRegex(CommandError, "account conflict") as error:
                self.bootstrap(BOOTSTRAP_ADMIN_EMAIL=self.email, BOOTSTRAP_ADMIN_PASSWORD=self.password)
        self.assertNotIn(self.email, str(error.exception))
        self.assertFalse(User.objects.exists())
