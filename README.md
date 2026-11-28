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

### 4. Migrate and create an admin
```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_hive      # optional: adds sample posts
```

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

The current 21 cases use Django's ORM and request client without PostgreSQL-specific requirements. SQLite cannot verify PostgreSQL transaction isolation, concurrent writes, row locks (`select_for_update()` has no effect on SQLite), or PostgreSQL-specific SQL and constraints.

For future backend-specific tests, use a disposable local or CI PostgreSQL instance with its own credentials and a role that can create databases on that instance. Add a separate settings module that inherits `settings_test` and replaces `DATABASES` using a dedicated test connection variable. Require an explicit local or CI test endpoint and fail if it is absent. Run that profile explicitly with Django's `--settings` option and use `TransactionTestCase` with separate connections for locking tests. Keep the existing Supabase project and its `test_postgres` database outside this workflow.

## Routes
| Path | Who | Purpose |
|---|---|---|
| `/accounts/signup/`, `/accounts/login/`, `/accounts/logout/` (POST) | everyone | Authentication |
| `/accounts/profile/` | logged in | Edit your own profile |
| `/dashboard/` | STUDENT | Community feed |
| `/dashboard/admin/` | ADMIN | Moderation and analytics |

Sign-ups always create `STUDENT` accounts. Admins are created with `createsuperuser`.
