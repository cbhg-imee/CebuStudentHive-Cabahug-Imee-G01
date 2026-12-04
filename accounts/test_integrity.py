from io import BytesIO
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .forms import UserProfileUpdateForm
from .models import User


class AccountIntegrityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("student@example.com", first_name="Original")

    def test_database_rejects_case_variant_email_and_invalid_role(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create(email="STUDENT@EXAMPLE.COM")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.user.pk).update(role="UNKNOWN")

    def test_profile_only_writes_changed_editable_fields(self):
        self.client.force_login(self.user)
        original_save = UserProfileUpdateForm.save
        user_id = self.user.pk

        def save_after_account_change(form, *args, **kwargs):
            User.objects.filter(pk=user_id).update(role=User.Role.ADMIN, last_name="Changed separately")
            return original_save(form, *args, **kwargs)

        url = reverse("accounts:profile")
        with patch.object(UserProfileUpdateForm, "save", save_after_account_change):
            response = self.client.post(url, {"first_name": "Updated", "email": self.user.email})
        self.assertRedirects(response, url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Updated")
        self.assertEqual(self.user.last_name, "Changed separately")
        self.assertEqual(self.user.role, User.Role.ADMIN)

    def test_concurrent_profile_email_conflict_preserves_original_profile(self):
        self.client.force_login(self.user)
        original_save = UserProfileUpdateForm.save
        claimed_email = "claimed@example.com"

        def save_after_email_claim(form, *args, **kwargs):
            User.objects.create_user(claimed_email)
            return original_save(form, *args, **kwargs)

        with patch.object(UserProfileUpdateForm, "save", save_after_email_claim):
            response = self.client.post(
                reverse("accounts:profile"), {"first_name": "Updated", "email": claimed_email},
            )
        self.assertContains(response, "Another account already uses this email.")
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Original")
        self.assertEqual(self.user.email, "student@example.com")

    def test_profile_upload_failure_rolls_back_text_changes(self):
        self.client.force_login(self.user)
        image = BytesIO()
        Image.new("RGB", (1, 1)).save(image, format="PNG")
        photo = SimpleUploadedFile("photo.png", image.getvalue(), content_type="image/png")
        data = {"first_name": "Updated", "email": self.user.email, "profile_photo": photo}

        with patch.object(User._meta.get_field("profile_photo").storage, "save", side_effect=OSError("media error")):
            response = self.client.post(reverse("accounts:profile"), data)
        self.assertContains(response, "The photo could not be saved.")
        self.assertNotContains(response, "media error")
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Original")
        self.assertFalse(self.user.profile_photo)
