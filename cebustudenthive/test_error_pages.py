from django.http import Http404
from django.test import Client, SimpleTestCase, override_settings
from django.urls import path, reverse

from .settings_base import BASE_DIR
from .urls import urlpatterns as application_urls


INTERNAL_DETAILS = "Internal test exception detail"


def missing(request):
    raise Http404(INTERNAL_DETAILS)


def broken(request):
    raise RuntimeError(INTERNAL_DETAILS)


def broken_context(request):
    raise AssertionError("The server error template must render without context processors.")


urlpatterns = [
    path("test-missing/", missing),
    path("test-broken/", broken),
    *application_urls,
]


@override_settings(DEBUG=False, ROOT_URLCONF=__name__)
class ErrorPageTests(SimpleTestCase):
    def test_custom_404_handles_unmatched_routes_and_omits_exception_details(self):
        for url in ("/not-a-real-route/", "/test-missing/"):
            response = self.client.get(url)
            self.assertTemplateUsed(response, "404.html")
            self.assertContains(response, "Page not found", status_code=404)
            self.assertContains(response, 'href="/"', status_code=404)
            self.assertNotContains(response, INTERNAL_DETAILS, status_code=404)

    @override_settings(TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": False,
        "OPTIONS": {"context_processors": [f"{__name__}.broken_context"]},
    }])
    def test_custom_500_needs_no_request_context_and_hides_the_exception(self):
        response = Client(raise_request_exception=False).get("/test-broken/")
        self.assertTemplateUsed(response, "500.html")
        self.assertContains(response, "Something went wrong", status_code=500)
        self.assertContains(response, "Return to Cebu Student Hive", status_code=500)
        self.assertNotContains(response, INTERNAL_DETAILS, status_code=500)
        self.assertNotContains(response, "Traceback", status_code=500)

    def test_csrf_failure_shows_recovery_message_without_internal_reason(self):
        response = Client(enforce_csrf_checks=True).post(reverse("accounts:signup"))
        self.assertTemplateUsed(response, "403_csrf.html")
        self.assertContains(response, "Request could not be verified", status_code=403)
        self.assertNotContains(response, "CSRF cookie not set", status_code=403)
