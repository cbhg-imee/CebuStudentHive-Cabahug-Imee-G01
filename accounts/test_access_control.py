import os
import runpy
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from .models import User


class AccountAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("student@example.com")
        cls.other = User.objects.create_user("other@example.com", first_name="Original")

    def test_signup_ignores_privilege_fields(self):
        url = reverse("accounts:signup")
        password = "synthetic-Password42!"
        data = {
            "first_name": "New", "last_name": "Student", "email": "new@example.com",
            "password1": password, "password2": password, "role": User.Role.ADMIN,
            "is_staff": "on", "is_superuser": "on",
        }
        self.assertRedirects(self.client.post(url, data), reverse("accounts:login"))
        created = User.objects.get(email=data["email"])
        self.assertEqual(created.role, User.Role.STUDENT)
        self.assertFalse(created.is_staff)
        self.assertFalse(created.is_superuser)

    def test_profile_ignores_forged_identity_and_privilege_fields(self):
        self.client.force_login(self.student)
        url = reverse("accounts:profile")
        response = self.client.post(url, {
            "first_name": "Updated", "email": self.student.email, "id": self.other.pk,
            "user_id": self.other.pk, "role": User.Role.ADMIN, "is_superuser": "on", "is_staff": "on",
        })
        self.assertRedirects(response, url)
        self.student.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.student.first_name, "Updated")
        self.assertEqual(self.student.role, User.Role.STUDENT)
        self.assertFalse(self.student.is_staff)
        self.assertFalse(self.student.is_superuser)
        self.assertEqual(self.other.first_name, "Original")

    def test_account_forms_reject_non_post_mutation_methods(self):
        self.client.force_login(self.student)
        for name in ("accounts:signup", "accounts:login"):
            response = Client().put(reverse(name), {"email": "new@example.com"})
            self.assertEqual(response.status_code, 405)
        profile = reverse("accounts:profile")
        for method in ("put", "patch", "delete"):
            with self.subTest(method=method):
                self.assertEqual(getattr(self.client, method)(profile).status_code, 405)
        self.assertEqual(self.client.get(profile).status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.first_name, "")
        self.assertEqual(User.objects.count(), 2)

    def test_account_post_forms_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        for name in ("accounts:signup", "accounts:login"):
            self.assertEqual(client.post(reverse(name)).status_code, 403)
        client.force_login(self.student)
        for name in ("accounts:profile", "accounts:logout"):
            self.assertEqual(client.post(reverse(name)).status_code, 403)
        self.assertEqual(client.get(reverse("accounts:profile")).status_code, 200)


class StaffAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = "synthetic-Password42!"
        cls.student_staff = User.objects.create_user("student-staff@example.com", cls.password, is_staff=True)
        cls.app_admin = User.objects.create_user("app-admin@example.com", role=User.Role.ADMIN)
        cls.staff_admin = User.objects.create_user("staff-admin@example.com", role=User.Role.ADMIN, is_staff=True)
        cls.superuser = User.objects.create_superuser("superuser@example.com", cls.password)
        cls.group = Group.objects.create(name="Delegated")
        cls.staff_admin.groups.add(cls.group)
        cls.staff_admin.user_permissions.add(*Permission.objects.filter(
            content_type__model__in=("user", "group"),
        ))

    def test_staff_site_requires_both_staff_and_admin_role(self):
        index = reverse("admin:index")
        login = reverse("admin:login")
        for user in (self.student_staff, self.app_admin):
            self.client.force_login(user)
            self.assertRedirects(self.client.get(index), f"{login}?next={index}")
        client = Client()
        response = client.post(login, {"username": self.student_staff.email, "password": self.password, "next": index})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", client.session)
        self.client.force_login(self.staff_admin)
        self.assertEqual(self.client.get(index).status_code, 200)

    def test_staff_permissions_cannot_escalate_through_users_or_groups(self):
        self.client.force_login(self.staff_admin)
        user_args = [self.staff_admin.pk]
        group_args = [self.group.pk]
        for name, args, data in (
            ("admin:accounts_user_add", [], {"email": "created@example.com"}),
            ("admin:accounts_user_change", user_args, {"is_superuser": "on"}),
            ("admin:auth_user_password_change", user_args, {}),
            ("admin:accounts_user_delete", user_args, {"post": "yes"}),
            ("admin:auth_group_add", [], {"name": "Unapproved"}),
            ("admin:auth_group_change", group_args, {"name": "Renamed"}),
            ("admin:auth_group_delete", group_args, {"post": "yes"}),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.client.post(reverse(name, args=args), data).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:accounts_user_change", args=user_args)).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:auth_group_change", args=group_args)).status_code, 200)
        self.staff_admin.refresh_from_db()
        self.group.refresh_from_db()
        self.assertFalse(self.staff_admin.is_superuser)
        self.assertEqual(self.group.name, "Delegated")

    def test_superuser_can_still_manage_groups_and_accounts(self):
        self.client.force_login(self.superuser)
        group_url = reverse("admin:auth_group_add")
        self.assertEqual(self.client.post(group_url, {"name": "New group", "_save": "Save"}).status_code, 302)
        self.assertTrue(Group.objects.filter(name="New group").exists())
        self.assertEqual(self.client.get(reverse("admin:accounts_user_add")).status_code, 200)


class DeploymentSettingsTests(SimpleTestCase):
    def load_application_settings(self, **environment):
        with (
            patch.dict(os.environ, {
                "SECRET_KEY": "synthetic-settings-key",
                "DATABASE_URL": "postgresql://unused:unused@127.0.0.1/unused",
                **environment,
            }, clear=True),
            patch("dotenv.load_dotenv"),
        ):
            return runpy.run_module("cebustudenthive.settings")

    def test_production_defaults_require_https_and_secure_cookies(self):
        config = self.load_application_settings()
        self.assertFalse(config["DEBUG"])
        for name in ("SECURE_SSL_REDIRECT", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "CSRF_COOKIE_HTTPONLY"):
            self.assertTrue(config[name])
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", config)

    def test_proxy_and_hsts_are_explicit_and_local_http_still_works(self):
        config = self.load_application_settings(TRUST_PROXY_HTTPS="true", SECURE_HSTS_SECONDS="3600")
        self.assertEqual(config["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(config["SECURE_HSTS_SECONDS"], 3600)

        config = self.load_application_settings(DEBUG="true", TRUST_PROXY_HTTPS="true", SECURE_HSTS_SECONDS="3600")
        self.assertTrue(config["DEBUG"])
        for name in ("SECURE_SSL_REDIRECT", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SECURE_HSTS_SECONDS"):
            self.assertFalse(config[name])
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", config)
