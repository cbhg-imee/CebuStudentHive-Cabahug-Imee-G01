from django.contrib import admin
from django.urls import include, path

from accounts.views import root_redirect

urlpatterns = [
    path("", root_redirect, name="root"),
    path("django-admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("dashboard/", include("dashboard.urls")),
]

handler403 = "django.views.defaults.permission_denied"
handler404 = "django.views.defaults.page_not_found"
