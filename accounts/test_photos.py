from io import BytesIO
from random import Random
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.test import RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone
from PIL import Image, PngImagePlugin
from storages.backends.s3 import S3Storage

from .models import User
from .photos import MAX_PHOTO_BYTES, MAX_PHOTO_REQUEST_BYTES, PhotoRequestLimit


class ProfilePhotoTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner@example.test")
        self.other = User.objects.create_user("other@example.test")
        self.client.force_login(self.owner)
        self.profile = reverse("accounts:profile")
        self.photo_url = reverse("accounts:profile_photo")

    def image(self, format_name="PNG", size=(8, 12), **options):
        with Image.new("RGB", size, "green") as image, BytesIO() as output:
            image.save(output, format=format_name, **options)
            return SimpleUploadedFile("original-name.bin", output.getvalue(), content_type="application/octet-stream")

    def upload(self, photo):
        return self.client.post(self.profile, {"email": self.owner.email, "profile_photo": photo})

    def set_photo(self, user, suffix):
        name = default_storage.save(
            f"profile_photos/{user.pk}-{suffix}.png", ContentFile(self.image(size=(8, 12 + user.pk)).read()),
        )
        user.profile_photo = name
        user.save(update_fields=["profile_photo"])
        return name

    def test_upload_normalizes_metadata_and_uses_generated_name(self):
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("private-note", "synthetic metadata")
        self.assertRedirects(self.upload(self.image(pnginfo=metadata)), self.profile)
        self.owner.refresh_from_db()
        self.assertRegex(self.owner.profile_photo.name, r"^profile_photos/[0-9a-f]{32}\.png$")
        with self.owner.profile_photo.open("rb") as photo, Image.open(photo) as result:
            self.assertEqual(result.size, (8, 12))
            self.assertNotIn("private-note", result.info)

    def test_jpeg_orientation_is_normalized_and_exif_is_removed(self):
        exif = Image.Exif()
        exif[274] = 6
        self.assertRedirects(self.upload(self.image("JPEG", exif=exif)), self.profile)
        self.owner.refresh_from_db()
        with self.owner.profile_photo.open("rb") as photo, Image.open(photo) as result:
            self.assertEqual(result.size, (12, 8))
            self.assertFalse(result.getexif())

    def test_rejects_non_image_unapproved_format_oversized_and_animated_uploads(self):
        with Image.new("RGB", (8, 12), "red") as second:
            animated = self.image(save_all=True, append_images=[second])
        for photo, message in (
            (self.image("GIF"), "Only JPEG and PNG are supported"),
            (SimpleUploadedFile("broken.png", b"bad image"), "Upload a valid image"),
            (self.image(size=(4097, 1)), "4096"),
            (animated, "single-frame"),
        ):
            with self.subTest(message=message):
                self.assertContains(self.upload(photo), message)
        oversized = SimpleUploadedFile("too-large.png", b"x" * (MAX_PHOTO_BYTES + 1))
        self.assertEqual(self.upload(oversized).status_code, 400)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.profile_photo)

    def test_delivery_requires_login_and_resolves_only_current_user(self):
        name = self.set_photo(self.owner, "owner")
        other_name = self.set_photo(self.other, "other")
        with default_storage.open(name) as photo:
            expected = photo.read()
        response = self.client.get(f"{self.photo_url}?user={self.other.pk}&key={other_name}")
        self.assertEqual(b"".join(response.streaming_content), expected)
        response.close()
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.client.post(self.photo_url).status_code, 405)
        self.client.logout()
        self.assertRedirects(self.client.get(self.photo_url), f"/accounts/login/?next={self.photo_url}")
        self.assertEqual(self.client.get(f"/media/{name}").status_code, 404)

    def test_growing_normalized_output_is_rejected_before_storage(self):
        old = self.set_photo(self.owner, "before-expanded-image")
        rng = Random(7409)
        size = (1280, 1280)
        with Image.frombytes("P", size, rng.randbytes(size[0] * size[1])) as image:
            image.putpalette(rng.randbytes(256 * 3))
            with BytesIO() as original, BytesIO() as output, image.convert("RGB") as normalized:
                image.save(original, format="PNG")
                normalized.save(output, format="PNG")
                self.assertLess(original.tell(), MAX_PHOTO_BYTES)
                self.assertGreater(output.tell(), MAX_PHOTO_BYTES)
                upload = SimpleUploadedFile("palette.png", original.getvalue())
        with patch.object(default_storage, "save") as save:
            response = self.client.post(
                self.profile, {"email": self.owner.email, "first_name": "Unsaved", "profile_photo": upload},
            )
        self.assertContains(response, "The processed photo must be 2 MiB or smaller.")
        save.assert_not_called()
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.first_name, "")
        self.assertEqual(self.owner.profile_photo.name, old)
        self.assertTrue(default_storage.exists(old))

    def test_photo_form_request_limit_applies_to_profile_and_staff(self):
        admin = User.objects.create_superuser("limit-admin@example.test")
        change_url = reverse("admin:accounts_user_change", args=[self.owner.pk])
        for path, user in ((self.profile, self.owner), (change_url, admin)):
            self.client.force_login(user)
            with self.subTest(path=path), patch("accounts.photos.normalize_photo") as normalize:
                oversized = self.client.generic("POST", path, b"x", CONTENT_LENGTH=str(MAX_PHOTO_REQUEST_BYTES + 1))
                self.assertEqual(oversized.status_code, 413)
                self.assertEqual(self.client.generic("POST", path, b"x", CONTENT_LENGTH="").status_code, 411)
                mixed = self.client.generic("POST", path, b"x", HTTP_TRANSFER_ENCODING="chunked")
                self.assertEqual(mixed.status_code, 400)
                normalize.assert_not_called()

    def test_body_limit_counts_a_stream_despite_misleading_length(self):
        limit = PhotoRequestLimit(lambda request: None)
        for size, status in ((17, 400), (MAX_PHOTO_REQUEST_BYTES + 1, 413)):
            request = RequestFactory().generic(
                "POST", self.profile, b"x" * size, content_type="multipart/form-data; boundary=fixture",
            )
            request.META["CONTENT_LENGTH"] = "1"
            request.resolver_match = resolve(self.profile)
            response = limit.process_view(request, None, (), {})
            self.assertEqual(response.status_code, status)
        with override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=16):
            response = self.client.generic("POST", self.profile, b"x" * 17, "application/x-www-form-urlencoded")
        self.assertEqual(response.status_code, 413)

    @override_settings(STORAGES={
        "default": {"BACKEND": "storages.backends.s3.S3Storage", "OPTIONS": {
            "bucket_name": "profile-photos", "endpoint_url": "https://storage.example.test",
            "access_key": "synthetic-access", "secret_key": "synthetic-secret",
            "region_name": "us-east-1", "querystring_expire": 60,
            "signature_version": "s3v4", "addressing_style": "path",
        }},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    @patch("botocore.httpsession.URLLib3Session.send", side_effect=AssertionError("Network disabled"))
    def test_s3_delivery_signs_for_60_seconds_and_falls_back_on_missing_or_failure(self, send):
        self.owner.profile_photo = "profile_photos/legacy.jpg"
        self.owner.save(update_fields=["profile_photo"])
        staff_url = reverse("admin:accounts_user_profile_photo", args=[self.owner.pk])
        with patch.object(S3Storage, "exists") as head_storage:
            self.assertEqual(self.client.head(staff_url).status_code, 302)
            response = self.client.head(self.photo_url)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("Location", response.headers)
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
            self.assertEqual(b"".join(response.streaming_content), b"")
            response.close()
            head_storage.assert_not_called()
        with patch.object(S3Storage, "exists", return_value=True) as exists:
            page = self.client.get(self.profile)
            self.assertNotContains(page, "X-Amz-Signature")
            self.assertContains(page, "data-profile-photo", count=2)
            exists.assert_not_called()
            response = self.client.get(self.photo_url)
            exists.assert_called_once_with("profile_photos/legacy.jpg")
        self.assertEqual(response.status_code, 302)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        query = parse_qs(urlsplit(response.headers["Location"]).query)
        self.assertEqual(query["X-Amz-Expires"], ["60"])
        for failure in (None, OSError("private provider detail")):
            with patch.object(S3Storage, "exists", return_value=False, side_effect=failure):
                response = self.client.get(self.photo_url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Content-Type"], "image/png")
                self.assertNotIn(b"private provider detail", response.content)
        self.owner.profile_photo = "profile_photos/../outside.png"
        self.owner.save(update_fields=["profile_photo"])
        with patch.object(S3Storage, "exists") as exists:
            self.assertEqual(self.client.get(self.photo_url).headers["Content-Type"], "image/png")
        exists.assert_not_called()
        send.assert_not_called()

    def test_replacement_retires_previous_photo_only_after_commit(self):
        old = self.set_photo(self.owner, "replace")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.upload(self.image()), self.profile)
            self.assertTrue(default_storage.exists(old))
        self.assertFalse(default_storage.exists(old))
        self.owner.refresh_from_db()
        self.assertTrue(default_storage.exists(self.owner.profile_photo.name))

    def test_replacement_preserves_a_shared_legacy_photo(self):
        old = self.set_photo(self.owner, "shared")
        self.other.profile_photo = old
        self.other.save(update_fields=["profile_photo"])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.upload(self.image()), self.profile)
        self.assertTrue(default_storage.exists(old))

    def test_failed_database_write_retains_old_photo_and_defers_orphan_cleanup(self):
        old = self.set_photo(self.owner, "rollback")
        original_save = User.save

        def save(user, *args, **kwargs):
            if kwargs.get("update_fields") == ["profile_photo"]:
                raise DatabaseError("synthetic database failure")
            return original_save(user, *args, **kwargs)

        with (
            self.captureOnCommitCallbacks(execute=True) as callbacks,
            patch.object(User, "save", save),
            patch.object(default_storage, "delete", wraps=default_storage.delete) as delete,
        ):
            with self.assertRaises(DatabaseError):
                self.upload(self.image())
        self.assertFalse(callbacks)
        delete.assert_not_called()
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.profile_photo.name, old)
        self.assertTrue(default_storage.exists(old))

    def test_staff_photo_access_and_upload_validation_require_superuser(self):
        staff = User.objects.create_user("staff@example.test", role=User.Role.ADMIN, is_staff=True)
        admin = User.objects.create_superuser("admin@example.test")
        name = self.set_photo(self.owner, "staff")
        photo_url = reverse("admin:accounts_user_profile_photo", args=[self.owner.pk])
        change_url = reverse("admin:accounts_user_change", args=[self.owner.pk])
        self.client.force_login(staff)
        self.assertEqual(self.client.get(photo_url).status_code, 403)
        self.client.force_login(admin)
        response = self.client.get(photo_url)
        self.assertEqual(response.status_code, 200)
        response.close()
        response = self.client.head(photo_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Location", response.headers)
        self.assertEqual(b"".join(response.streaming_content), b"")
        response.close()
        today = timezone.localdate().isoformat()
        fields = {"email": self.owner.email, "role": self.owner.role, "is_active": "on",
                  "date_joined_0": today, "date_joined_1": "12:00:00"}
        response = self.client.post(change_url, {**fields, "profile_photo": self.image("GIF")})
        self.assertContains(response, "Only JPEG and PNG are supported")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(change_url, {**fields, "profile_photo": self.image()})
            self.assertEqual(response.status_code, 302)
        self.assertFalse(default_storage.exists(name))
        self.owner.refresh_from_db()
        self.assertRegex(self.owner.profile_photo.name, r"^profile_photos/[0-9a-f]{32}\.png$")
        replacement = self.owner.profile_photo.name
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(change_url, {**fields, "clear_profile_photo": "on"}).status_code, 302)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.profile_photo)
        self.assertFalse(default_storage.exists(replacement))
