import os
from contextlib import closing

from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.test.runner import DiscoverRunner

from .settings_test import *

LOCAL_HOST = "127.0.0.1"
LOCAL_PORT = "55432"
LOCAL_MAINTENANCE_DATABASE = "postgres"
LOCAL_TEST_DATABASE = "test_pd3_cebustudenthive"
LOCAL_TEST_ROLE = "pd3_hive_test"

test_user = os.environ.get("PD3_PG_TEST_USER")
test_password = os.environ.get("PD3_PG_TEST_PASSWORD")
if test_user != LOCAL_TEST_ROLE or not test_password or not test_password.strip():
    raise ImproperlyConfigured(
        "Set PD3_PG_TEST_USER to pd3_hive_test and supply PD3_PG_TEST_PASSWORD in this process."
    )

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": LOCAL_HOST,
        "PORT": LOCAL_PORT,
        "NAME": LOCAL_MAINTENANCE_DATABASE,
        "USER": test_user,
        "PASSWORD": test_password,
        "OPTIONS": {"hostaddr": LOCAL_HOST, "connect_timeout": 5},
        "TEST": {"NAME": LOCAL_TEST_DATABASE},
    }
}
TEST_RUNNER = "cebustudenthive.settings_test_postgresql.LocalPostgreSQLTestRunner"


class LocalPostgreSQLTestRunner(DiscoverRunner):
    def run_tests(self, test_labels, **kwargs):
        if self.keepdb or self.parallel not in (0, 1) or not self.interactive:
            raise ImproperlyConfigured(
                "Run the local PostgreSQL profile without --keepdb, --parallel, or --noinput."
            )

        # Django replaces its default connection during setup. Keep the run lock
        # on a separate maintenance connection until test database teardown ends.
        with closing(connections["default"].copy(alias="pd3_test_guard")) as guard:
            with guard.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT inet_server_addr() = %s::inet AND inet_server_port() = %s
                        AND current_database() = %s AND current_user = %s
                        AND rolcanlogin AND rolcreatedb AND NOT rolsuper
                        AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls
                        AND NOT rolinherit AND NOT EXISTS (
                            SELECT 1 FROM pg_catalog.pg_auth_members WHERE member = roles.oid
                        )
                    FROM pg_catalog.pg_roles AS roles
                    WHERE rolname = session_user
                    """,
                    [LOCAL_HOST, int(LOCAL_PORT), LOCAL_MAINTENANCE_DATABASE, LOCAL_TEST_ROLE],
                )
                if cursor.fetchone() != (True,):
                    raise ImproperlyConfigured("The PostgreSQL endpoint or test role failed the safety check.")

                cursor.execute("SELECT pg_try_advisory_lock(hashtext(%s)::bigint)", [LOCAL_TEST_DATABASE])
                if not cursor.fetchone()[0]:
                    raise ImproperlyConfigured("Another run already holds the local PostgreSQL test lock.")

                cursor.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_database WHERE datname = %s)",
                    [LOCAL_TEST_DATABASE],
                )
                if cursor.fetchone()[0]:
                    raise ImproperlyConfigured(
                        "test_pd3_cebustudenthive already exists. Inspect it before retrying."
                    )
            return super().run_tests(test_labels, **kwargs)
