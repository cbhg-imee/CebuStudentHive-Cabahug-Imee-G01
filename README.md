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

## Setup

### 1. Install

Use Python 3.13 with the latest patch release as the development baseline for Django 5.2.

```bash
git clone <repo-url>
cd CebuStudentHive-Cabahug-Imee-G1
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Supabase database
1. Create a project at <https://supabase.com> and save the database password.
2. Open **Connect** (or **Project Settings → Database**) and copy the **Session pooler** URI.
3. Replace `[YOUR-PASSWORD]` in the URI with your database password.

### 3. Environment variables
```bash
cp .env.example .env
```
Edit `.env` and set `SECRET_KEY` and `DATABASE_URL`.

Use `DEBUG=True` for local HTTP development. With `DEBUG=False` (the default), Django redirects to HTTPS and marks session and CSRF cookies as secure. Set `ALLOWED_HOSTS` to the deployed hostnames. Enable `TRUST_PROXY_HTTPS=True` only when a trusted reverse proxy overwrites `X-Forwarded-Proto` and the app is accessible only through that proxy. Set `SECURE_HSTS_SECONDS` after verifying HTTPS for the deployment.

### 4. Migrate and create an admin
```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_hive      # optional, DEBUG=True only: adds sample posts
```

The seeder gives newly created sample accounts an unusable password. It leaves existing accounts alone. If an older deployment used the seeder, review any existing demo account and disable its login or rotate its credentials. Treat the former sample password as exposed because it was shipped in repository history.

### 5. Run
```bash
python manage.py runserver
```
Open <http://127.0.0.1:8000/>.

## Automated tests

Run the following command from the repository root with the virtual environment active.

```bash
python manage.py test
```

`manage.py` selects `cebustudenthive.settings_test` for the test command, even if the shell has inherited the application settings module. Test settings load shared Django settings directly, so the command can run without `.env` or a database URL. The database and uploaded media live in memory, and Django uses a test-only signing key. Each run starts with a fresh database and needs no database deletion prompt. Other management commands use the normal application settings by default.

The default suite skips the four PostgreSQL concurrency tests. SQLite runs the portable regressions, but cannot verify PostgreSQL transaction isolation or row locks.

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
    python manage.py test dashboard.test_postgresql_integrity --settings cebustudenthive.settings_test_postgresql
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
