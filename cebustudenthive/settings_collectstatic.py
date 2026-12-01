from .settings_test import *

# Build the production manifest without loading .env or configuring PostgreSQL.
DATABASES = {"default": {"ENGINE": "django.db.backends.dummy"}}
STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": PRODUCTION_STATICFILES_BACKEND},
}
