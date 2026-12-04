from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("signup/", views.SignUpView.as_view(), name="signup"),
    path("login/", views.CustomLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),  # POST only
    path("profile/", views.ProfileUpdateView.as_view(), name="profile"),
    path("profile/photo/", views.current_profile_photo, name="profile_photo"),
]
