import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, IntegrityError, connection, transaction

from accounts.models import User


class Command(BaseCommand):
    help = "Provision the first operational administrator from process environment variables."

    def handle(self, *args, **options):
        email = os.getenv("BOOTSTRAP_ADMIN_EMAIL")
        password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD")
        if email is None and password is None:
            self.stdout.write("Administrator bootstrap skipped; credentials are not configured.")
            return
        if not email or not email.strip() or not password or not password.strip():
            raise CommandError("Administrator bootstrap requires both nonblank credential variables.")

        email = User.objects.normalize_email(email.strip()).lower()
        try:
            User._meta.get_field("email").clean(email, None)
        except ValidationError:
            raise CommandError("Administrator bootstrap email is invalid.") from None

        try:
            with transaction.atomic():
                if connection.vendor == "postgresql":
                    # Serialize bootstrap runs even when two invocations use different emails.
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ["cebustudenthive.bootstrap_admin"])

                existing = User.objects.matching_email(email).first()
                if existing:
                    if not all((existing.is_active, existing.is_admin_role, existing.is_staff, existing.is_superuser)):
                        raise CommandError("The requested address is already in use by an incompatible account.")
                    self.stdout.write("Administrator already exists; bootstrap skipped.")
                    return
                if User.objects.filter(is_superuser=True).exists():
                    raise CommandError("An operational administrator already exists; bootstrap cannot create another.")

                validate_password(password, user=User(email=email))
                User.objects.create_superuser(email, password, role=User.Role.ADMIN)
        except ValidationError:
            raise CommandError("The bootstrap password does not meet Django's password requirements.") from None
        except IntegrityError:
            raise CommandError("An account conflict prevented administrator bootstrap.") from None
        except DatabaseError:
            raise CommandError("Administrator bootstrap could not complete the database operation.") from None

        self.stdout.write("Operational administrator created.")
