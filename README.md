# Cebu Student Hive

**Repository:** `CebuStudentHive-Cabahug-Imee-G01`
**Author:** Imee Cabahug 

Cebu Student Hive is a community platform where Cebu college and university students discover, share, and verify local student discounts, quiet study spots, campus workshops and events, and scholarships. Students confirm each other's posts with votes and comments, and admins review submissions before they appear in the feed.

**Stack:** Django, Bootstrap 5.3 (CDN) with Bootstrap Icons, vanilla JavaScript, Supabase (PostgreSQL).

## Features
- Email-only authentication (`USERNAME_FIELD = 'email'`) with a custom user manager
- Signup, login, and POST-only logout with Bootstrap alerts
- Two roles, `STUDENT` and `ADMIN`, with role-based redirects and a custom `403.html` for blocked access
- Profile page where users edit only their own details
- Student feed with Card/Compact view toggle, instant up/downvotes, and collapsible threaded comments
- Admin dashboard with KPI cards and an approve/reject moderation queue
- Light and dark themes

## Local evaluation with SQLite

Use Python 3.13.18 from `.python-version`. In the checkout, create and
activate a fresh virtual environment with that interpreter, then install
the pinned packages.

```powershell
python -m venv .venv
. .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
```

Generate a local signing key in the current PowerShell process. Keep the
same local key across restarts if you need to preserve local sessions.

```powershell
$env:APP_ENV = 'local'
$env:DB_BACKEND = 'sqlite'
$env:DEBUG = 'True'
$env:ALLOWED_HOSTS = 'localhost,127.0.0.1'
$env:SECRET_KEY = python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --noinput
python manage.py migrate --check
python manage.py test --noinput
python manage.py collectstatic --noinput --settings cebustudenthive.settings_collectstatic
```

For an administrator, use the bootstrap procedure below. Then run
`python manage.py runserver 127.0.0.1:8000` and open <http://127.0.0.1:8000/>.
SQLite uses the Git-ignored `db.sqlite3` in the checkout. Explicit SQLite
mode ignores `DATABASE_URL` and requires no Supabase credentials. Local mode
also selects SQLite when both the backend and the database URL are absent.
Use `DB_BACKEND=postgresql` with a valid URI for local PostgreSQL. A configured
PostgreSQL connection never falls back to SQLite on failure.

`python manage.py seed_hive` can add sample posts in debug mode. It leaves
existing accounts alone and gives the new demo account an unusable password.
Treat the former sample password as exposed because it was shipped in
repository history. Disable affected legacy demo accounts or rotate their
passwords if they are still active.

### Bootstrap the first operational administrator

After migrations, use a trusted workstation connected to the intended
database. The command skips an existing matching active administrator with
staff and superuser access. It refuses to create a second superuser or
change an existing account's password or privileges. Keep this account
private. Use separate synthetic accounts for evaluation, with application
moderation access only when needed.

```powershell
$hiveBootstrapPassword = Read-Host 'New administrator password' -AsSecureString
try {
    $env:BOOTSTRAP_ADMIN_EMAIL = Read-Host 'Administrator email'
    $env:BOOTSTRAP_ADMIN_PASSWORD = [pscredential]::new('bootstrap', $hiveBootstrapPassword).GetNetworkCredential().Password
    python manage.py bootstrap_admin
} finally {
    Remove-Item Env:BOOTSTRAP_ADMIN_EMAIL,Env:BOOTSTRAP_ADMIN_PASSWORD -ErrorAction SilentlyContinue
    $hiveBootstrapPassword.Dispose()
}
```

With both bootstrap variables removed, future runs skip provisioning.
Keep bootstrap credentials out of Render service configuration and Git.

## Render deployment

Use the native Python web service with `main` as the deployment branch.
Render reads `3.13.18` from `.python-version`. Any Render `PYTHON_VERSION`
override must match the pin.

Configure the service environment before starting the app.

- Set `APP_ENV=production`, `DB_BACKEND=postgresql`, and `DEBUG=False`.
  Generate and store a stable `SECRET_KEY` in Render.
- Both `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` are required. Set
  `ALLOWED_HOSTS` to the exact deployment hostname, without its scheme, port,
  or path. Set `CSRF_TRUSTED_ORIGINS` to the exact HTTPS origin for that
  hostname, without a path or trailing slash. For additional approved
  hostnames or origins, use comma-separated entries. Include the Render
  hostname and HTTPS origin even when using a custom domain.
- Keep `TRUST_PROXY_HTTPS` off until the trusted proxy's handling of
  `X-Forwarded-Proto` is verified. Enable it when the proxy overwrites that
  header and clients cannot bypass the proxy. Configure `SECURE_HSTS_SECONDS`
  after confirming HTTPS and testing for redirect loops.
- Copy the session pooler URI from the Supabase project's **Connect** panel
  for `DATABASE_URL` with
  `sslmode=verify-full`. Supply the downloaded Supabase CA through a Render
  secret file and set `DB_SSL_ROOT_CERT` to its runtime path under
  `/etc/secrets/`, or pass the path via `sslrootcert` in the URI. Configure
  `DB_CONN_MAX_AGE` if needed. It defaults to 60 seconds in production and
  600 in development. Use 0 to close the connection after each request.

### Build command

```sh
python -m pip install -r requirements.txt && python manage.py collectstatic --noinput --settings cebustudenthive.settings_collectstatic
```

### Start command

```sh
gunicorn cebustudenthive.wsgi:application --bind "0.0.0.0:$PORT" --workers 1
```

The build settings use the production WhiteNoise manifest backend and disable
database connections. They load neither `.env` nor the PostgreSQL configuration.
Gunicorn runs on Render's Linux runtime. Use an approved operator workstation
to verify the Supabase target and run `python manage.py migrate --plan` and
`python manage.py migrate --check`. Apply only approved pending migrations.
Run bootstrap separately only if a first administrator is needed.

### Persistent profile photos

Before deploying, create a **private** Supabase Storage bucket named
`profile-photos` and set a 2 MiB limit and the `image/jpeg` and `image/png`
allowlist. Enable S3 compatibility and use the direct Storage endpoint from
the dashboard. Configure `SUPABASE_S3_ENDPOINT`, `SUPABASE_S3_REGION`,
`SUPABASE_S3_ACCESS_KEY_ID`, and `SUPABASE_S3_SECRET_ACCESS_KEY` in Render
using the placeholders in `.env.example`. Standard Supabase S3 keys can
access all project buckets and bypass Storage RLS. Keep them server-side
and rotate them if exposed. Production startup requires all four values.

Django sessions authorize photo downloads. Users can fetch their own photo
and superusers have a protected staff-site link. The server issues
non-cacheable redirects to 60-second signed downloads. A copied signed
URL can be used until it expires. Keep signed URLs out of logs and
screenshots. Local development and evaluation store photos on disk.
Both test profiles keep media in memory. Static collection uses neither
the database nor production storage.

Uploads are limited to 2 MiB, a single JPEG or PNG frame, and 4096 pixels
per side. The profile and staff forms have a separate 3 MiB total request
limit, including multipart overhead. They require a fixed-length request
body. The HTTP server must enforce consistent request framing.

Start on Render Free with one synchronous Gunicorn worker. Two local Windows
processes processing rotated 4096 × 4096 synthetic photos had a combined
sum of individual peak working sets of about 377 MiB. Validate Linux worker
memory under the deployed workload before raising concurrency.

The app re-encodes uploads without metadata and generates the
object key. Existing relative keys are preserved. Missing photos and
legacy files outside the supported formats show a placeholder. Before
switching an existing deployment, inventory referenced keys, copy only
approved photos to the same keys, and verify the copied images. Apply
`Cache-Control: private, no-store` to those objects and keep a separate
media backup.
The database backup does not include the stored photo bytes. Successful
replacements retire unreferenced previous photos after commit. Uncertain
uploads, cleanup failures, and photos left by deleted accounts need
manual reconciliation. The application does not bulk-delete objects.

### Verify a clean checkout

Check out the exact release commit into a fresh directory. Use Python
3.13.18 with a new virtual environment, no existing `.env` or SQLite file,
and no inherited deployment credentials. Run the local evaluation commands
above and smoke-test login, submission, moderation, and static assets.
Repeat dependency installation, static collection, and Gunicorn startup
on Linux. Test PostgreSQL concurrency separately with the disposable
profile below.

## Automated tests

Run the following command from the repository root with the virtual environment active.

```bash
python manage.py test
```

`manage.py` selects `cebustudenthive.settings_test` for the test command, even if the shell has inherited the application settings module. Test settings load shared Django settings directly, so the command can run without `.env` or a database URL. The database and uploaded media live in memory, and Django uses a test-only signing key. Each run starts with a fresh database and needs no database deletion prompt. Other management commands use the normal application settings by default.

The default suite skips the seven PostgreSQL-specific tests. SQLite runs the portable regressions, but cannot verify PostgreSQL transaction isolation or row locks.

### Disposable PostgreSQL concurrency tests

This profile uses the disposable local instance at `127.0.0.1:55432`, the local `postgres` maintenance database, and a fresh `test_pd3_cebustudenthive` test database. It inherits in-memory media storage from the SQLite profile. The runner verifies the local endpoint and restricted role before database setup, serializes runs, and refuses to proceed if the test database already exists. Use the command below without overriding the runner or adding database reuse or parallel flags.

With the local server running, create the test role once. PowerShell prompts for the local admin password, and `psql` prompts twice for a new test-role password. Use local-only passwords.

```powershell
$psql = 'C:\PD3-PostgreSQL\pgsql\bin\psql.exe'
$localAdmin = 'host=127.0.0.1 hostaddr=127.0.0.1 port=55432 dbname=postgres user=pd3_local_admin'
& $psql -X -W -d $localAdmin -v ON_ERROR_STOP=1 --single-transaction `
    -c '\conninfo' `
    -c 'CREATE ROLE pd3_hive_test LOGIN CREATEDB NOSUPERUSER NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;' `
    -c '\password pd3_hive_test'
```

From the repository root with the virtual environment active, run the PostgreSQL cases. The credentials are scoped to the current PowerShell process and cleared after the command exits. The profile does not read `.env` or `DATABASE_URL`.

```powershell
$testPassword = Read-Host 'Password for pd3_hive_test' -AsSecureString
try {
    $env:PD3_PG_TEST_USER = 'pd3_hive_test'
    $env:PD3_PG_TEST_PASSWORD = [pscredential]::new('pd3_hive_test', $testPassword).GetNetworkCredential().Password
    python manage.py test dashboard.test_postgresql_integrity accounts.test_postgresql_photos --settings cebustudenthive.settings_test_postgresql
} finally {
    Remove-Item Env:PD3_PG_TEST_USER,Env:PD3_PG_TEST_PASSWORD -ErrorAction SilentlyContinue
    $testPassword.Dispose()
}
```

Django creates and removes the dedicated test database during the run. The cases use synthetic users, submissions, and votes. The separate SQLite profile can still run the system and migration consistency checks without a PostgreSQL connection.

```powershell
python manage.py check --settings cebustudenthive.settings_test
python manage.py makemigrations --check --dry-run --settings cebustudenthive.settings_test
git diff --check
```

## Routes
| Path | Who | Purpose |
|---|---|---|
| `/accounts/signup/`, `/accounts/login/`, `/accounts/logout/` (POST) | everyone | Authentication |
| `/accounts/profile/` | logged in | Edit your own profile |
| `/dashboard/` | STUDENT | Community feed |
| `/dashboard/admin/` | ADMIN | Moderation and analytics |

Sign-ups always create `STUDENT` accounts. Admins are created with `createsuperuser`.

The student role can submit, vote, and comment. The application admin role reviews pending submissions. The separate Django staff site requires both the admin role and staff status. Staff can view submissions with the relevant permission and can remove comments or votes when granted the corresponding delete permission. Only superusers can manage user accounts, reset another user's password, or change groups through the staff site. Staff can still change their own password.
