from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from queue import Queue
from time import monotonic, sleep
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.core.files.storage import InMemoryStorage, default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, connections, transaction
from django.test import Client, TransactionTestCase
from django.urls import reverse
from PIL import Image

from .models import User


local_postgresql = (
    settings.SETTINGS_MODULE == "cebustudenthive.settings_test_postgresql" and connection.vendor == "postgresql"
)


@skipUnless(local_postgresql, "Requires the disposable local PostgreSQL test profile")
class PostgreSQLPhotoTests(TransactionTestCase):
    databases = {"default"} if local_postgresql else set()

    def setUp(self):
        self.assertIsInstance(default_storage, InMemoryStorage)
        self.owner = User.objects.create_user("photo-owner@example.test", first_name="Original")
        self.client.force_login(self.owner)
        self.url = reverse("accounts:profile")
        self.previous = default_storage.save("profile_photos/previous.png", self.image("white"))
        self.owner.profile_photo = self.previous
        self.owner.save(update_fields=["profile_photo"])

    def image(self, color):
        with Image.new("RGB", (8, 8), color) as image, BytesIO() as output:
            image.save(output, format="PNG")
            return SimpleUploadedFile("synthetic.png", output.getvalue(), content_type="image/png")

    def submit_photo(self, client, color):
        return client.post(self.url, {
            "email": self.owner.email, "first_name": "Updated", "profile_photo": self.image(color),
        })

    def test_concurrent_replacements_wait_and_keep_the_committed_photo(self):
        competitor = Client()
        competitor.force_login(self.owner)
        backend_pids = Queue()
        delete = default_storage.delete

        def delete_unreferenced(name):
            self.assertFalse(User.objects.filter(profile_photo=name).exists())
            delete(name)

        def replace_in_other_transaction():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_pids.put(cursor.fetchone()[0])
                return self.submit_photo(competitor, "blue").status_code
            finally:
                connections.close_all()

        with (
            ThreadPoolExecutor(max_workers=1) as pool,
            patch.object(default_storage, "delete", side_effect=delete_unreferenced) as cleanup,
        ):
            with transaction.atomic():
                self.assertEqual(self.submit_photo(self.client, "red").status_code, 302)
                self.owner.refresh_from_db()
                first_key = self.owner.profile_photo.name
                self.assertTrue(default_storage.exists(self.previous))
                future = pool.submit(replace_in_other_transaction)
                pid = backend_pids.get(timeout=10)
                deadline = monotonic() + 10
                with connection.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                        if cursor.fetchone()[0]:
                            break
                        self.assertFalse(future.done(), "Competing replacement did not wait for commit")
                        self.assertLess(monotonic(), deadline, "Competing replacement did not acquire a lock wait")
                        sleep(0.01)
            self.assertEqual(future.result(timeout=10), 302)
        self.owner.refresh_from_db()
        final_key = self.owner.profile_photo.name
        self.assertNotIn(final_key, (first_key, self.previous))
        self.assertCountEqual([call.args[0] for call in cleanup.call_args_list], [first_key, self.previous])
        self.assertFalse(default_storage.exists(first_key))
        self.assertFalse(default_storage.exists(self.previous))
        with default_storage.open(final_key, "rb") as stored, Image.open(stored) as installed:
            self.assertEqual(installed.getpixel((0, 0)), (0, 0, 255))

    def test_failed_database_update_preserves_the_previous_photo_and_text(self):
        original_save = User.save

        def fail_photo_update(user, *args, **kwargs):
            if kwargs.get("update_fields") == ["profile_photo"]:
                raise DatabaseError("Synthetic photo write failure")
            return original_save(user, *args, **kwargs)

        self.client.raise_request_exception = False
        with (
            patch.object(User, "save", fail_photo_update),
            patch.object(default_storage, "delete", wraps=default_storage.delete) as cleanup,
        ):
            self.assertEqual(self.submit_photo(self.client, "red").status_code, 500)
        cleanup.assert_not_called()
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.first_name, "Original")
        self.assertEqual(self.owner.profile_photo.name, self.previous)
        self.assertTrue(default_storage.exists(self.previous))

    def test_shared_object_survives_replacement_until_its_last_reference_is_replaced(self):
        other = User.objects.create_user("other-photo@example.test", profile_photo=self.previous)
        with patch.object(default_storage, "delete", wraps=default_storage.delete) as cleanup:
            self.assertEqual(self.submit_photo(self.client, "red").status_code, 302)
        cleanup.assert_not_called()
        other.refresh_from_db()
        self.assertEqual(other.profile_photo.name, self.previous)
        self.assertTrue(default_storage.exists(self.previous))
        self.client.force_login(other)
        response = self.client.post(self.url, {"email": other.email, "profile_photo": self.image("blue")})
        self.assertEqual(response.status_code, 302)
        other.refresh_from_db()
        self.assertFalse(default_storage.exists(self.previous))
        self.assertTrue(default_storage.exists(other.profile_photo.name))
