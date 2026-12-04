from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import GroupAdmin as DjangoGroupAdmin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils.html import format_html
from django.views.decorators.http import require_safe

from .forms import ProfilePhotoField
from .models import User
from .photos import PhotoStorageError, lock_photo, photo_response, retire_photo_after_commit, store_photo


class AdminUserCreationForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("email", "first_name", "last_name", "role")


class AdminUserChangeForm(UserChangeForm):
    profile_photo = ProfilePhotoField(required=False)
    clear_profile_photo = forms.BooleanField(required=False, label="Remove current photo")

    class Meta(UserChangeForm.Meta):
        model = User

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("clear_profile_photo") and "profile_photo" in self.changed_data:
            self.add_error("profile_photo", "Choose either a new photo or removal.")
        return cleaned


class SuperuserWritesMixin:
    def has_add_permission(self, request):
        return request.user.is_superuser and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_delete_permission(request, obj)


admin.site.unregister(Group)


@admin.register(Group)
class GroupAdmin(SuperuserWritesMixin, DjangoGroupAdmin):
    pass


@admin.register(User)
class UserAdmin(SuperuserWritesMixin, DjangoUserAdmin):
    add_form = AdminUserCreationForm
    form = AdminUserChangeForm
    readonly_fields = ("current_photo_link",)
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "role", "is_staff")
    list_filter = ("role", "is_staff", "is_active")
    search_fields = ("email", "first_name", "last_name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": (
            "first_name", "last_name", "university", "contact_number", "bio",
            "current_photo_link", "profile_photo", "clear_profile_photo",
        )}),
        ("Access", {"fields": ("role", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "first_name", "last_name", "role", "password1", "password2")}),)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except PhotoStorageError as error:
            self.message_user(request, str(error), level=messages.ERROR)
            return redirect(request.path)

    def save_model(self, request, obj, form, change):
        if not change:
            return super().save_model(request, obj, form, change)
        old_photo = lock_photo(obj)
        if form.cleaned_data.get("clear_profile_photo"):
            obj.profile_photo = ""
        elif "profile_photo" in form.changed_data:
            store_photo(obj)
        else:
            obj.profile_photo = old_photo
        super().save_model(request, obj, form, change)
        retire_photo_after_commit(obj, old_photo)

    @admin.display(description="Current photo")
    def current_photo_link(self, obj):
        if obj and obj.profile_photo:
            url = reverse("admin:accounts_user_profile_photo", args=[obj.pk])
            return format_html('<a href="{}">View photo</a>', url)
        return "No photo"

    def get_urls(self):
        return [
            path("<int:object_id>/profile-photo/", self.admin_site.admin_view(require_safe(self.view_photo)),
                 name="accounts_user_profile_photo"),
            *super().get_urls(),
        ]

    def view_photo(self, request, object_id):
        if not self.has_change_permission(request):
            raise PermissionDenied
        user = self.get_object(request, str(object_id))
        if user is None:
            raise Http404
        return photo_response(user.profile_photo, head=request.method == "HEAD")
