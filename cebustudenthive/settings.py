import os

import dj_database_url
from dotenv import load_dotenv

from .settings_base import *

load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = os.getenv("DEBUG", "True") == "True"
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")]

# Supabase (PostgreSQL) only. Connection string comes from DATABASE_URL in .env.
DATABASES = {
    "default": dj_database_url.parse(
        os.environ["DATABASE_URL"],
        conn_max_age=600,
        ssl_require=os.getenv("DB_SSL_REQUIRE", "True") == "True",
    )
}
