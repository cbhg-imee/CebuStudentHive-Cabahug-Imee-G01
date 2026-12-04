import os
from pathlib import Path
from urllib.parse import urlsplit

import dj_database_url
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import URLValidator
from django.http.request import split_domain_port
from dotenv import load_dotenv

from .settings_base import *


def required_env(name):
    value = os.getenv(name)
    if not value or not value.strip():
        raise ImproperlyConfigured(f"{name} must be set.")
    return value


def nonnegative_int_env(name, default):
    try:
        value = int(os.getenv(name, str(default)))
        if value >= 0:
            return value
    except ValueError:
        pass
    raise ImproperlyConfigured(f"{name} must be a nonnegative integer.")


def https_origins(raw_value):
    origins = [value.strip() for value in raw_value.split(",") if value.strip()]
    validate_url = URLValidator(schemes=["https"])
    for origin in origins:
        try:
            parsed = urlsplit(origin)
            validate_url(origin)
            if (
                origin != f"https://{parsed.netloc}"
                or parsed.username is not None
                or "*" in parsed.netloc
                or parsed.port == 0
            ):
                raise ValueError
        except (ValueError, ValidationError):
            raise ImproperlyConfigured(
                "CSRF_TRUSTED_ORIGINS must contain only explicit HTTPS origins without paths or credentials."
            ) from None
    return origins


def database_settings(local):
    backend = os.getenv("DB_BACKEND", "").strip().lower()
    if backend not in ("", "postgresql", "sqlite"):
        raise ImproperlyConfigured("DB_BACKEND must be postgresql or sqlite when set.")
    if backend == "sqlite" and not local:
        raise ImproperlyConfigured("SQLite is only allowed when APP_ENV=local.")
    if local and (backend == "sqlite" or (not backend and "DATABASE_URL" not in os.environ)):
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}

    database_url = required_env("DATABASE_URL")
    max_age = nonnegative_int_env("DB_CONN_MAX_AGE", 600 if local else 60)
    try:
        config = dj_database_url.parse(database_url, conn_max_age=max_age)
    except ValueError:
        raise ImproperlyConfigured("DATABASE_URL is invalid.") from None

    if config["ENGINE"] != "django.db.backends.postgresql":
        raise ImproperlyConfigured("DATABASE_URL must use PostgreSQL. Select local SQLite with DB_BACKEND instead.")

    options = config.setdefault("OPTIONS", {})
    if local:
        if os.getenv("DB_SSL_REQUIRE", "True").strip().lower() == "true":
            options.setdefault("sslmode", "require")
        return config

    if not config.get("HOST") or config["HOST"].startswith(("/", "@")) or not config.get("NAME"):
        raise ImproperlyConfigured("Production DATABASE_URL must specify a TCP host and database name.")
    if options.get("sslmode") != "verify-full":
        raise ImproperlyConfigured("Production DATABASE_URL must specify sslmode=verify-full.")

    ca_file = os.getenv("DB_SSL_ROOT_CERT") or options.get("sslrootcert")
    if not ca_file:
        raise ImproperlyConfigured("Production PostgreSQL requires a CA file via DB_SSL_ROOT_CERT or sslrootcert.")
    try:
        ca_path = Path(str(ca_file)).expanduser().resolve()
        with ca_path.open("rb") as certificate:
            if not certificate.read(1):
                raise OSError
    except (OSError, RuntimeError, ValueError):
        raise ImproperlyConfigured("The PostgreSQL CA file must be readable and nonempty.") from None
    options["sslrootcert"] = str(ca_path)
    options["gssencmode"] = "disable"
    return config


load_dotenv(BASE_DIR / ".env")

APP_ENV = os.getenv("APP_ENV", "production").strip().lower()
if APP_ENV not in ("local", "production"):
    raise ImproperlyConfigured("APP_ENV must be local or production.")
local = APP_ENV == "local"
render_hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip().lower()
on_render = bool(render_hostname or os.getenv("RENDER_SERVICE_ID")) or os.getenv("RENDER", "").lower() == "true"
if local and on_render:
    raise ImproperlyConfigured("Render requires APP_ENV=production.")

DEBUG = os.getenv("DEBUG", "False").strip().lower() == "true"
if DEBUG and not local:
    raise ImproperlyConfigured("DEBUG can only be enabled when APP_ENV=local.")
SECRET_KEY = required_env("SECRET_KEY")
raw_hosts = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1" if local else "")
ALLOWED_HOSTS = [host.strip().lower() for host in raw_hosts.split(",") if host.strip()]
if not ALLOWED_HOSTS or any(
    host.startswith(".") or split_domain_port(host)[0] != host for host in ALLOWED_HOSTS
):
    raise ImproperlyConfigured("ALLOWED_HOSTS must contain explicit hostnames without wildcards or ports.")
CSRF_TRUSTED_ORIGINS = https_origins(os.getenv("CSRF_TRUSTED_ORIGINS", ""))
if not local and not any(f"https://{host}" in CSRF_TRUSTED_ORIGINS for host in ALLOWED_HOSTS):
    raise ImproperlyConfigured("CSRF_TRUSTED_ORIGINS must include the HTTPS origin of a production ALLOWED_HOSTS entry.")
if render_hostname and (
    render_hostname not in ALLOWED_HOSTS or f"https://{render_hostname}" not in CSRF_TRUSTED_ORIGINS
):
    raise ImproperlyConfigured("ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS must include the Render deployment domain.")

SECURE_SSL_REDIRECT = not DEBUG
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else nonnegative_int_env("SECURE_HSTS_SECONDS", 0)
if not DEBUG and os.getenv("TRUST_PROXY_HTTPS", "False").strip().lower() == "true":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

DATABASES = {"default": database_settings(local)}

if not DEBUG:
    MIDDLEWARE = [MIDDLEWARE[0], "whitenoise.middleware.WhiteNoiseMiddleware", *MIDDLEWARE[1:]]
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": PRODUCTION_STATICFILES_BACKEND},
    }

if not local:
    from botocore.config import Config

    storage_endpoint = required_env("SUPABASE_S3_ENDPOINT").rstrip("/")
    try:
        endpoint = urlsplit(storage_endpoint)
        if (
            endpoint.scheme != "https" or not endpoint.hostname
            or not endpoint.hostname.endswith(".storage.supabase.co")
            or storage_endpoint != f"https://{endpoint.hostname}/storage/v1/s3"
        ):
            raise ValueError
    except ValueError:
        raise ImproperlyConfigured("SUPABASE_S3_ENDPOINT must be the HTTPS Supabase Storage S3 endpoint.") from None

    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": "profile-photos",
            "endpoint_url": storage_endpoint,
            "region_name": required_env("SUPABASE_S3_REGION"),
            "access_key": required_env("SUPABASE_S3_ACCESS_KEY_ID"),
            "secret_key": required_env("SUPABASE_S3_SECRET_ACCESS_KEY"),
            "security_token": None,
            "session_profile": None,
            "verify": True,
            "querystring_auth": True,
            "querystring_expire": 60,
            "default_acl": None,
            "file_overwrite": False,
            "object_parameters": {"CacheControl": "private, no-store"},
            "client_config": Config(
                signature_version="s3v4", s3={"addressing_style": "path"},
                connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2},
                request_checksum_calculation="when_required", response_checksum_validation="when_required",
            ),
        },
    }
    # SDK diagnostic logs can include request headers or complete signed URLs.
    LOGGING = {
        "version": 1,
        "disable_existing_loggers": False,
        "handlers": {"discard_storage_diagnostics": {"class": "logging.NullHandler"}},
        "loggers": {
            name: {"handlers": ["discard_storage_diagnostics"], "propagate": False}
            for name in ("boto3", "botocore", "s3transfer")
        },
    }
