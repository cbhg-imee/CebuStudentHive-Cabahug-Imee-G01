# Cebu Student Hive

- **Repository:** [CebuStudentHive-Cabahug-Imee-G01](https://github.com/cbhg-imee/CebuStudentHive-Cabahug-Imee-G01)
- **Author:** Imee Cabahug
- **Live application:** [cebustudenthive.onrender.com](https://cebustudenthive.onrender.com)

Cebu Student Hive is a community information system for Cebu college and university
students to discover and share student discounts, study spots, campus events, and
scholarship opportunities. Administrators review submissions before they appear
in the community feed, where students can vote and discuss them.

The verified PD4 application release,
[`718853fe3a803f2718f0f2ee762d49254bfe1c9c`](https://github.com/cbhg-imee/CebuStudentHive-Cabahug-Imee-G01/commit/718853fe3a803f2718f0f2ee762d49254bfe1c9c),
was deployed on December 4, 2026.

## Evaluation Access

Open the [application sign-in page](https://cebustudenthive.onrender.com/accounts/login/)
and use the dedicated test account for the role being assessed.

| Role | Email | Test Password |
| --- | --- | --- |
| Student | evaluation.student@example.com | `StudentEval26!` |
| Administrator | evaluation.admin@example.com | `AdminEval26!` |

Students land at `/dashboard/`. Administrators land at `/dashboard/admin/`.
These test accounts are for authorized academic evaluation and are separate
from personal and operational accounts. The evaluation Administrator can
moderate submissions in the application and has no Django staff or superuser
privileges. Render Free cold starts may delay the first page load after inactivity.

1. Sign in as the Student and browse approved submissions using keyword search
   and category filters.
2. Inspect voting, comments, threaded replies, and **My Submissions**. Use
   designated demonstration submissions for interactions. If testing creation
   is necessary, create a clearly labeled demonstration submission.
3. Sign out, then sign in as the Administrator. Inspect the dashboard statistics
   and the pending queue. Approve or reject only designated demonstration
   submissions to test moderation.
4. Sign out, then sign in again as the Student to verify the resulting status.
   Leave legitimate community submissions unchanged during evaluation.

## Features

- Student registration, email login, POST-only logout, and role-based Student
  and Administrator dashboards.
- Self-service profile editing and private, persistent profile photos.
- Approved community feed with keyword search, category filters, and four
  fixed categories: Student Discounts, Study Spots, Campus Events, and Scholarships.
- Student submission creation and status tracking. Students can edit or delete
  their own pending submissions.
- Administrator approval or rejection of pending submissions and basic counts
  for submission statuses, students, votes, and comments.
- One upvote or downvote per student per approved post. Selecting the opposite
  vote changes it. Selecting the same vote removes it.
- Comments and threaded replies on approved submissions, card and compact feed
  layouts, and light and dark themes.
- Server-side validation, role and ownership checks, CSRF protection, database
  constraints, and transactional safeguards. Branded error pages cover access
  denial, CSRF failure, missing pages, and server errors.

## Technology stack

- Python `3.13.18` and Django `5.2.19`.
- HTML, CSS, JavaScript, and Bootstrap `5.3.3` with Bootstrap Icons.
- Supabase PostgreSQL and private Supabase Storage through its S3-compatible interface.
- Gunicorn `27.0.1` and WhiteNoise `6.12.0` on Render's native Python service.
- Git and GitHub for version control and review.

These versions are pinned or referenced in the repository's
[`.python-version`](.python-version), [`requirements.txt`](requirements.txt),
and [base template](templates/base.html).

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
private. This procedure provisions an operational superuser. The dedicated
evaluation Administrator can moderate in the application without Django staff
or superuser privileges.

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

## Deployment Steps Followed

1. Prepared production-compatible Django settings and pinned the Python runtime
   and dependencies.
2. Defined secure production environment settings, including the production
   hostname, HTTPS CSRF origin, trusted HTTPS proxy, and secure cookies.
3. Verified the Supabase PostgreSQL schema and migration history, and checked
   backup recovery on an isolated local instance.
4. Verified PostgreSQL Session pooler connectivity using TLS `verify-full`
   and the trusted Supabase CA.
5. Configured and verified the private Supabase Storage bucket for profile photos.
6. Integrated [production settings](https://github.com/cbhg-imee/CebuStudentHive-Cabahug-Imee-G01/pull/11)
   and [persistent media](https://github.com/cbhg-imee/CebuStudentHive-Cabahug-Imee-G01/pull/13)
   into `develop`, then released `develop` to `main` through
   [PR #14](https://github.com/cbhg-imee/CebuStudentHive-Cabahug-Imee-G01/pull/14).
7. Configured Render's native Python web service to deploy from `main`.
   Supplied the production environment variables and trusted database CA,
   and set the isolated static build and single-worker Gunicorn commands below.
8. Deployed the PD4 application release on December 4, 2026. Completed hosted
   functionality, security, photo persistence, and evaluation readiness checks.

## Render deployment

The deployed app uses Render's native Python web service and the `main`
branch. To reproduce the deployment, use the same Python `3.13.18` pin from
`.python-version`. Any Render `PYTHON_VERSION` override must match the pin.

Configure the service environment before starting the app. See
[`.env.example`](.env.example) for variable names and placeholders.

- Set `APP_ENV=production`, `DB_BACKEND=postgresql`, and `DEBUG=False`.
  Generate and store a stable `SECRET_KEY` in Render. Production settings
  enforce HTTPS redirects and secure session and CSRF cookies.
- Set `ALLOWED_HOSTS=cebustudenthive.onrender.com` and
  `CSRF_TRUSTED_ORIGINS=https://cebustudenthive.onrender.com` for this service.
  Allowed hosts are hostnames without a scheme, port, or path. Trusted origins
  are exact HTTPS origins without a path or trailing slash. For additional
  approved hostnames or origins, use comma-separated entries. Include the
  Render hostname and HTTPS origin even when using a custom domain.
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
gunicorn cebustudenthive.wsgi:application --bind "0.0.0.0:$PORT" --workers 1 --worker-class sync
```

The build settings use the production WhiteNoise manifest backend and disable
database connections. They load neither `.env` nor the PostgreSQL configuration.
Gunicorn runs on Render's Linux runtime. Use an approved operator workstation
to verify the Supabase target and run `python manage.py migrate --plan` and
`python manage.py migrate --check`. Apply only approved pending migrations.
Keep migrations separate from build and startup. Run bootstrap separately
only if a first administrator is needed.

### Persistent profile photos

Production stores profile photos in the **private** Supabase Storage bucket
`profile-photos` with a 2 MiB limit and an `image/jpeg` and `image/png`
allowlist. This storage persists across Render restarts and deploys. To
reproduce the setup, enable S3 compatibility and use the direct Storage
endpoint from the Supabase dashboard. Configure `SUPABASE_S3_ENDPOINT`,
`SUPABASE_S3_REGION`,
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

The app normalizes image orientation, re-encodes uploads without metadata,
and generates the object key. Existing relative keys are preserved. Missing
photos and legacy files outside the supported formats show a placeholder. Before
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

The verified release baseline is **117 distinct automated test cases**.
The default run passed 110 and skipped seven PostgreSQL-specific cases.
All seven passed separately against isolated local PostgreSQL. SQLite runs
the portable regressions. The PostgreSQL cases verify isolation and row locks.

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
| `/accounts/signup/`, `/accounts/login/` | Signed-out visitors | Student registration and sign-in |
| `/accounts/logout/` (POST) | Signed-in users | End the session |
| `/accounts/profile/`, `/accounts/profile/photo/` | Signed-in users | Edit your own profile and view your own photo |
| `/dashboard/` | STUDENT | Community feed |
| `/dashboard/submit/` (POST), `/dashboard/submissions/` | STUDENT | Create and track your submissions |
| `/dashboard/submissions/<pk>/edit/`, `/dashboard/submissions/<pk>/delete/` | STUDENT owner | Edit or confirm deletion of your own pending submission |
| `/dashboard/vote/<pk>/`, `/dashboard/comment/<pk>/` (POST) | STUDENT | Vote or discuss an approved submission |
| `/dashboard/admin/` | ADMIN | Moderation queue and basic statistics |
| `/dashboard/admin/moderate/<pk>/<action>/` (POST) | ADMIN | Approve or reject a pending submission |
| `/django-admin/` | Active ADMIN with Django staff status | Django staff administration, subject to permissions |

Public sign-ups always create `STUDENT` accounts. An operational superuser can
create an application `ADMIN` through Django admin and leave staff and
superuser privileges unset.

The student role can submit, vote, and comment. The application admin role reviews pending submissions. The separate Django staff site requires both the admin role and staff status. Staff can view submissions with the relevant permission and can remove comments or votes when granted the corresponding delete permission. Only superusers can manage user accounts, reset another user's password, or change groups through the staff site. Staff can still change their own password.

## Known limitations

- Render Free has limited computing resources. Cold starts after inactivity can
  delay the first request.
- Render instance storage is ephemeral. Application records and profile photos
  persist externally in Supabase PostgreSQL and Supabase Storage.
- Hosted access requires an internet connection. The accuracy of community
  posts depends on student submissions and moderation.

## Project documentation

- [Final Software Design Document (SDD)](docs/CebuStudentHive-Cabahug-Imee-G01-SRS.pdf)
- [PD2 Completion Report](docs/CebuStudentHive-Cabahug-Imee-G01-PD2.pdf)
- [PD3 Hardening Report](docs/CebuStudentHive-Cabahug-Imee-G01-PD3.pdf)
- [Final Increment Progress Report](docs/CebuStudentHive-Cabahug-Imee-G01-Progress.pdf)
