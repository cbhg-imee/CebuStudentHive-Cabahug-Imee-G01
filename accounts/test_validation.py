from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import User


class AccountValidationTests(TestCase):
    def test_signup_displays_missing_whitespace_and_invalid_email_errors(self):
        response = self.client.post(reverse("accounts:signup"), {
            "first_name": "   ", "email": "invalid", "password1": "   ", "password2": "   ",
        })
        self.assertContains(response, "Enter a valid email address.")
        self.assertContains(response, "Enter a password.")
        self.assertContains(response, "Confirm your password.")
        self.assertEqual(set(response.context["form"].errors), {
            "first_name", "last_name", "email", "password1", "password2",
        })
        self.assertFalse(User.objects.exists())

    def test_signup_checks_password_against_account_fields(self):
        response = self.client.post(reverse("accounts:signup"), {
            "first_name": "SyntheticCharacter", "last_name": "Example", "email": "character@example.com",
            "password1": "SyntheticCharacter", "password2": "SyntheticCharacter",
        })
        self.assertContains(response, "The password is too similar to the first name.")
        self.assertFalse(User.objects.exists())

    def test_signup_and_login_preserve_significant_password_whitespace(self):
        password = "  !Unusual-phrase.764#  "
        email = "example@example.com"
        self.assertRedirects(self.client.post(reverse("accounts:signup"), {
            "first_name": "Example", "last_name": "Student", "email": email,
            "password1": password, "password2": password,
        }), reverse("accounts:login"))
        self.assertFalse(User.objects.get(email=email).check_password(password.strip()))
        self.assertRedirects(self.client.post(reverse("accounts:login"), {
            "username": email, "password": password,
        }), reverse("dashboard:home"))

    def test_login_rejects_an_email_longer_than_the_model_field(self):
        email = "a" * 60 + "@" + ".".join(["b" * 63] * 3 + ["example"])
        response = self.client.post(reverse("accounts:login"), {"username": email, "password": "irrelevant"})
        self.assertContains(response, "Ensure this value has at most 254 characters")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_profile_shows_invalid_image_length_and_duplicate_email_without_saving(self):
        owner = User.objects.create_user("owner@example.com", first_name="Original")
        User.objects.create_user("other@example.com")
        self.client.force_login(owner)
        response = self.client.post(reverse("accounts:profile"), {
            "first_name": "Changed", "email": " OTHER@example.com ", "bio": "x" * 501,
            "profile_photo": SimpleUploadedFile("photo.png", b"not an image", content_type="image/png"),
        })
        self.assertContains(response, "Another account already uses this email.")
        self.assertContains(response, "Upload a valid image.")
        self.assertContains(response, "Ensure this value has at most 500 characters")
        owner.refresh_from_db()
        self.assertEqual(owner.first_name, "Original")
        self.assertFalse(owner.profile_photo)
