from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.generic import CreateView, UpdateView

from .forms import EmailLoginForm, StudentSignUpForm, UserProfileUpdateForm
from .models import User
from .photos import PhotoStorageError, lock_photo, photo_response, retire_photo_after_commit, store_photo


ACCOUNT_FORM_METHODS = ["get", "head", "post", "options"]


def role_home(user):
    """Landing URL for a user, based on role."""
    return reverse("dashboard:admin_panel" if user.role == User.Role.ADMIN else "dashboard:home")


def root_redirect(request):
    if request.user.is_authenticated:
        return redirect(role_home(request.user))
    return redirect("accounts:login")


@method_decorator(sensitive_post_parameters("password1", "password2"), name="dispatch")
class SignUpView(CreateView):
    http_method_names = ACCOUNT_FORM_METHODS
    form_class = StudentSignUpForm
    template_name = "registration/signup.html"
    success_url = reverse_lazy("accounts:login")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(role_home(request.user))
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            with transaction.atomic():
                response = super().form_valid(form)
        except IntegrityError:
            if not User.objects.matching_email(form.cleaned_data["email"]).exists():
                raise
            form.add_error("email", "An account with this email already exists.")
            return self.form_invalid(form)
        messages.success(self.request, "Account created. Log in to join the Hive.")
        return response

    def form_invalid(self, form):
        messages.error(self.request, "We couldn't create your account. Fix the highlighted fields.")
        return super().form_invalid(form)


class CustomLoginView(LoginView):
    http_method_names = ACCOUNT_FORM_METHODS
    template_name = "registration/login.html"
    authentication_form = EmailLoginForm
    redirect_authenticated_user = True

    def get_default_redirect_url(self):
        return role_home(self.request.user)

    def form_invalid(self, form):
        messages.error(self.request, "Login failed. Check your email and password.")
        return super().form_invalid(form)


class ProfileUpdateView(LoginRequiredMixin, UpdateView):
    http_method_names = ACCOUNT_FORM_METHODS
    model = User
    form_class = UserProfileUpdateForm
    template_name = "accounts/profile.html"
    success_url = reverse_lazy("accounts:profile")

    def get_object(self, queryset=None):
        # Ownership lock: there is no pk in the URL, and only the current user is ever returned.
        return self.request.user

    def form_valid(self, form):
        self.object = form.save(commit=False)
        updated_fields = form.changed_data
        if updated_fields:
            try:
                with transaction.atomic():
                    if "profile_photo" in updated_fields:
                        old_photo = lock_photo(self.object)
                    # Check database field changes before writing any uploaded file.
                    text_fields = [field for field in updated_fields if field != "profile_photo"]
                    if text_fields:
                        self.object.save(update_fields=text_fields)
                    if "profile_photo" in updated_fields:
                        store_photo(self.object)
                        self.object.save(update_fields=["profile_photo"])
                        retire_photo_after_commit(self.object, old_photo)
            except PhotoStorageError as error:
                self.object.profile_photo = old_photo
                form.add_error("profile_photo", str(error))
                return self.form_invalid(form)
            except IntegrityError:
                if "email" not in updated_fields or not User.objects.matching_email(
                    form.cleaned_data["email"],
                ).exclude(pk=self.object.pk).exists():
                    raise
                form.add_error("email", "Another account already uses this email.")
                return self.form_invalid(form)
        messages.success(self.request, "Profile updated.")
        return HttpResponseRedirect(self.get_success_url())

    def form_invalid(self, form):
        messages.error(self.request, "Profile not saved. Fix the highlighted fields.")
        return super().form_invalid(form)


@never_cache
@login_required
@require_safe
def current_profile_photo(request):
    return photo_response(request.user.profile_photo, head=request.method == "HEAD")
