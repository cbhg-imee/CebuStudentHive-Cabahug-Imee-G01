import os
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ImproperlyConfigured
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
    database_url = "postgresql://unused:unused@127.0.0.1/unused"

    def setUp(self):
        temporary_directory = self.enterContext(TemporaryDirectory())
        self.ca_file = Path(temporary_directory) / "test-ca.crt"
        self.ca_file.write_text("Readable fixture for the offline settings test.", encoding="ascii")

    def load_application_settings(self, **environment):
        environment = {
            "SECRET_KEY": "synthetic-settings-key",
            "DATABASE_URL": f"{self.database_url}?sslmode=verify-full",
            "DB_SSL_ROOT_CERT": str(self.ca_file),
            "ALLOWED_HOSTS": "hive.example.test",
            "CSRF_TRUSTED_ORIGINS": "https://hive.example.test",
            "SUPABASE_S3_ENDPOINT": "https://fixture.storage.supabase.co/storage/v1/s3",
            "SUPABASE_S3_REGION": "fixture-region",
            "SUPABASE_S3_ACCESS_KEY_ID": "fixture-access",
            "SUPABASE_S3_SECRET_ACCESS_KEY": "fixture-secret",
            **environment,
        }
        with (
            patch.dict(os.environ, {name: value for name, value in environment.items() if value is not None}, clear=True),
            patch("dotenv.load_dotenv"),
        ):
            return runpy.run_module("cebustudenthive.settings")

    def test_production_defaults_require_https_and_secure_cookies(self):
        config = self.load_application_settings()
        self.assertFalse(config["DEBUG"])
        for name in ("SECURE_SSL_REDIRECT", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "CSRF_COOKIE_HTTPONLY"):
            self.assertTrue(config[name])
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", config)

    def test_production_requires_explicit_hosts_and_nonblank_secrets(self):
        for name, value in (
            ("ALLOWED_HOSTS", ""), ("ALLOWED_HOSTS", "*"), ("ALLOWED_HOSTS", ".example.test"),
            ("ALLOWED_HOSTS", "https://hive.example.test"), ("ALLOWED_HOSTS", "hive.example.test:443"),
            ("SECRET_KEY", " "), ("DATABASE_URL", ""),
        ):
            with self.subTest(name=name, value=value), self.assertRaisesRegex(ImproperlyConfigured, name):
                self.load_application_settings(**{name: value})

    def test_local_sqlite_is_explicit_and_ignores_an_inherited_postgresql_url(self):
        with patch("dj_database_url.parse") as parse:
            for database_url in (None, "invalid-url"):
                with self.subTest(database_url=database_url):
                    config = self.load_application_settings(
                        APP_ENV="local", DB_BACKEND="sqlite", DATABASE_URL=database_url,
                        ALLOWED_HOSTS=None, CSRF_TRUSTED_ORIGINS=None, DB_SSL_ROOT_CERT=None,
                    )
                    self.assertFalse(config["DEBUG"])
                    database = config["DATABASES"]["default"]
                    self.assertEqual(database["ENGINE"], "django.db.backends.sqlite3")
                    self.assertEqual(database["NAME"], config["BASE_DIR"] / "db.sqlite3")
                    self.assertEqual(config["ALLOWED_HOSTS"], ["localhost", "127.0.0.1"])
        parse.assert_not_called()

    def test_local_fallback_only_applies_when_database_url_and_backend_are_absent(self):
        database = self.load_application_settings(APP_ENV="local", DATABASE_URL=None)["DATABASES"]["default"]
        self.assertEqual(database["ENGINE"], "django.db.backends.sqlite3")
        for database_url, message in ((None, "must be set"), ("", "must be set"), ("invalid-url", "is invalid")):
            with self.subTest(database_url=database_url), self.assertRaisesRegex(
                ImproperlyConfigured, f"DATABASE_URL {message}",
            ):
                self.load_application_settings(
                    APP_ENV="local", DB_BACKEND="postgresql" if database_url is None else None,
                    DATABASE_URL=database_url,
                )
        with self.assertRaisesRegex(ImproperlyConfigured, "must use PostgreSQL"):
            self.load_application_settings(APP_ENV="local", DATABASE_URL="sqlite://:memory:")

    def test_production_and_render_reject_local_sqlite(self):
        with self.assertRaisesRegex(ImproperlyConfigured, "SQLite is only allowed"):
            self.load_application_settings(DB_BACKEND="sqlite")
        with self.assertRaisesRegex(ImproperlyConfigured, "Render requires APP_ENV=production"):
            self.load_application_settings(APP_ENV="local", DB_BACKEND="sqlite", RENDER="true")
        with self.assertRaisesRegex(ImproperlyConfigured, "DATABASE_URL must be set"):
            self.load_application_settings(DATABASE_URL=None)
        with self.assertRaisesRegex(ImproperlyConfigured, "DEBUG can only be enabled"):
            self.load_application_settings(DEBUG="true")

    def test_render_hostname_is_required_in_hosts_and_https_origins(self):
        hostname = "hive-fixture.onrender.com"
        origin = f"https://{hostname}"
        config = self.load_application_settings(
            RENDER="true", RENDER_EXTERNAL_HOSTNAME=hostname, ALLOWED_HOSTS=hostname,
            CSRF_TRUSTED_ORIGINS=origin,
        )
        self.assertEqual(config["ALLOWED_HOSTS"], [hostname])
        self.assertEqual(config["CSRF_TRUSTED_ORIGINS"], [origin])
        for hosts, origins in (
            ("hive.example.test", "https://hive.example.test"),
            (f"{hostname},hive.example.test", "https://hive.example.test"),
        ):
            with self.assertRaisesRegex(ImproperlyConfigured, "Render deployment domain"):
                self.load_application_settings(
                    RENDER_EXTERNAL_HOSTNAME=hostname, ALLOWED_HOSTS=hosts, CSRF_TRUSTED_ORIGINS=origins,
                )
        with self.assertRaisesRegex(ImproperlyConfigured, "production ALLOWED_HOSTS"):
            self.load_application_settings(CSRF_TRUSTED_ORIGINS=None)

    def test_csrf_trusted_origins_require_explicit_https_origins(self):
        config = self.load_application_settings(
            CSRF_TRUSTED_ORIGINS="https://hive.example.test, https://review.example.test:8443",
        )
        self.assertEqual(
            config["CSRF_TRUSTED_ORIGINS"],
            ["https://hive.example.test", "https://review.example.test:8443"],
        )
        for origin in (
            "http://hive.example.test", "https://*.example.test", "https://hive.example.test/",
            "https://hive.example.test?query", "https://hive.example.test#fragment",
            "https://user@hive.example.test", "https://hive.example.test:99999",
        ):
            with self.subTest(origin=origin), self.assertRaisesRegex(ImproperlyConfigured, "CSRF_TRUSTED_ORIGINS"):
                self.load_application_settings(CSRF_TRUSTED_ORIGINS=origin)

    def test_production_preserves_verify_full_and_accepts_ca_in_url(self):
        query = urlencode({"sslmode": "verify-full", "sslrootcert": self.ca_file})
        config = self.load_application_settings(
            DATABASE_URL=f"{self.database_url}?{query}", DB_SSL_ROOT_CERT="", DB_CONN_MAX_AGE="0",
        )["DATABASES"]["default"]
        self.assertEqual(config["OPTIONS"]["sslmode"], "verify-full")
        self.assertEqual(config["OPTIONS"]["sslrootcert"], str(self.ca_file.resolve()))
        self.assertEqual(config["OPTIONS"]["gssencmode"], "disable")
        self.assertEqual(config["CONN_MAX_AGE"], 0)

    def test_production_rejects_tls_downgrades_and_non_postgresql_database(self):
        for suffix in ("", "?sslmode=require", "?sslmode=verify-ca", "?sslmode=disable"):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ImproperlyConfigured, "verify-full"):
                self.load_application_settings(DATABASE_URL=self.database_url + suffix, DB_SSL_REQUIRE="False")
        with self.assertRaisesRegex(ImproperlyConfigured, "PostgreSQL"):
            self.load_application_settings(DATABASE_URL="sqlite://:memory:")
        with self.assertRaisesRegex(ImproperlyConfigured, "TCP host"):
            self.load_application_settings(DATABASE_URL="postgresql:///unused?sslmode=verify-full")

    def test_production_requires_readable_nonempty_ca_file(self):
        empty_file = self.ca_file.with_name("empty.crt")
        empty_file.touch()
        for ca_file in ("", str(self.ca_file.with_name("missing.crt")), str(empty_file), str(self.ca_file.parent)):
            with self.subTest(ca_file=ca_file), self.assertRaisesRegex(ImproperlyConfigured, "CA file"):
                self.load_application_settings(DB_SSL_ROOT_CERT=ca_file)

    def test_database_connection_lifetime_and_development_tls(self):
        config = self.load_application_settings()["DATABASES"]["default"]
        self.assertEqual(config["CONN_MAX_AGE"], 60)
        self.assertEqual(config["OPTIONS"]["sslmode"], "verify-full")
        with self.assertRaisesRegex(ImproperlyConfigured, "DB_CONN_MAX_AGE"):
            self.load_application_settings(DB_CONN_MAX_AGE="-1")
        config = self.load_application_settings(APP_ENV="local", DATABASE_URL=self.database_url)["DATABASES"]["default"]
        self.assertEqual(config["CONN_MAX_AGE"], 600)
        self.assertEqual(config["OPTIONS"]["sslmode"], "require")
        config = self.load_application_settings(APP_ENV="local", DATABASE_URL=self.database_url, DB_SSL_REQUIRE="False")
        self.assertNotIn("sslmode", config["DATABASES"]["default"]["OPTIONS"])

    def test_production_and_isolated_collection_use_same_manifest_backend(self):
        production = self.load_application_settings()
        self.assertEqual(production["MIDDLEWARE"][:2], [
            "django.middleware.security.SecurityMiddleware",
            "whitenoise.middleware.WhiteNoiseMiddleware",
        ])
        with patch.dict(os.environ, {}, clear=True), patch("dotenv.load_dotenv") as load_dotenv:
            build = runpy.run_module("cebustudenthive.settings_collectstatic")
        load_dotenv.assert_not_called()
        self.assertEqual(build["DATABASES"]["default"]["ENGINE"], "django.db.backends.dummy")
        self.assertEqual(build["STORAGES"]["staticfiles"], production["STORAGES"]["staticfiles"])
        self.assertEqual(production["STORAGES"]["default"]["BACKEND"], "storages.backends.s3.S3Storage")
        self.assertEqual(build["STORAGES"]["default"]["BACKEND"], "django.core.files.storage.InMemoryStorage")

    def test_production_media_requires_explicit_supabase_settings(self):
        for name in (
            "SUPABASE_S3_ENDPOINT", "SUPABASE_S3_REGION", "SUPABASE_S3_ACCESS_KEY_ID", "SUPABASE_S3_SECRET_ACCESS_KEY",
        ):
            with self.subTest(name=name), self.assertRaisesRegex(ImproperlyConfigured, name):
                self.load_application_settings(**{name: None})
        for endpoint in ("http://fixture.storage.supabase.co/storage/v1/s3", "https://other.test/storage/v1/s3"):
            with self.assertRaisesRegex(ImproperlyConfigured, "SUPABASE_S3_ENDPOINT"):
                self.load_application_settings(SUPABASE_S3_ENDPOINT=endpoint)
        options = self.load_application_settings()["STORAGES"]["default"]["OPTIONS"]
        self.assertEqual(options["bucket_name"], "profile-photos")
        self.assertEqual(options["querystring_expire"], 60)
        self.assertTrue(options["querystring_auth"])
        self.assertFalse(options["file_overwrite"])
        self.assertIsNone(options["default_acl"])

    def test_local_media_needs_no_supabase_storage_configuration(self):
        config = self.load_application_settings(APP_ENV="local", SUPABASE_S3_ENDPOINT=None)
        self.assertEqual(config["STORAGES"]["default"]["BACKEND"], "django.core.files.storage.FileSystemStorage")

    def test_proxy_and_hsts_are_explicit_and_local_http_still_works(self):
        config = self.load_application_settings(TRUST_PROXY_HTTPS="true", SECURE_HSTS_SECONDS="3600")
        self.assertEqual(config["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(config["SECURE_HSTS_SECONDS"], 3600)

        config = self.load_application_settings(
            APP_ENV="local", DEBUG="true", TRUST_PROXY_HTTPS="true", SECURE_HSTS_SECONDS="3600",
        )
        self.assertTrue(config["DEBUG"])
        for name in ("SECURE_SSL_REDIRECT", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SECURE_HSTS_SECONDS"):
            self.assertFalse(config[name])
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", config)
