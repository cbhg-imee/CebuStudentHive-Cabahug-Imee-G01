from django.contrib.admin import AdminSite
from django.contrib.admin.forms import AdminAuthenticationForm


class StaffLoginForm(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_admin_role:
            raise self.get_invalid_login_error()


class StaffAdminSite(AdminSite):
    login_form = StaffLoginForm

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_admin_role
