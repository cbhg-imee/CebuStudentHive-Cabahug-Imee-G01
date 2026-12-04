from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm

from .models import User
from .photos import normalize_photo


class ProfilePhotoField(forms.FileField):
    widget = forms.FileInput(attrs={"accept": "image/jpeg,image/png"})

    def to_python(self, data):
        uploaded = super().to_python(data)
        return normalize_photo(uploaded) if uploaded is not None else None


class BootstrapFormMixin:
    """Applies Bootstrap 5 classes to widgets and flags invalid fields with is-invalid."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = f"{field.widget.attrs.get('class', '')} {css}".strip()

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            if name in self.fields:
                attrs = self.fields[name].widget.attrs
                if "is-invalid" not in attrs.get("class", ""):
                    attrs["class"] = f"{attrs.get('class', '')} is-invalid".strip()


class StudentSignUpForm(BootstrapFormMixin, forms.ModelForm):
    password1 = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Confirm password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        labels = {"email": "Email address"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        self.fields["email"].widget.attrs["autofocus"] = True

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.matching_email(email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and not p1.strip():
            self.add_error("password1", "Enter a password.")
        if p2 and not p2.strip():
            self.add_error("password2", "Confirm your password.")
        if "password1" in cleaned and "password2" in cleaned and p1 != p2:
            self.add_error("password2", "Passwords do not match.")
        return cleaned

    def _post_clean(self):
        super()._post_clean()
        if self.cleaned_data.get("password1") and self.cleaned_data.get("password2"):
            try:
                password_validation.validate_password(self.cleaned_data["password1"], self.instance)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)

    def save(self, commit=True):
        d = self.cleaned_data
        return User.objects.create_user(
            email=d["email"], password=d["password1"],
            first_name=d["first_name"], last_name=d["last_name"],
        )


class EmailLoginForm(BootstrapFormMixin, AuthenticationForm):
    username = forms.EmailField(
        label="Email address", max_length=User._meta.get_field("email").max_length,
        widget=forms.EmailInput(attrs={"autofocus": True}),
    )
    password = forms.CharField(
        label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    error_messages = {
        "invalid_login": "Incorrect email or password. Check both and try again.",
        "inactive": "This account is inactive.",
    }

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()


class UserProfileUpdateForm(BootstrapFormMixin, forms.ModelForm):
    profile_photo = ProfilePhotoField(required=False)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "university", "contact_number", "bio", "profile_photo"]
        widgets = {
            "bio": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {"university": "University / school"}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.matching_email(email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another account already uses this email.")
        return email
