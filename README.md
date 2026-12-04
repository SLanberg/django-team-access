# Django users and teams

Django 5.2 project using SQLite (`db.sqlite3`), email authentication, and Django Admin.

## Start the server on macOS

Double-click `start_server.command` in Finder. It opens Terminal, creates `.venv`
if needed, installs dependencies if needed, applies migrations, and runs the
server at http://127.0.0.1:8001/. The homepage redirects to Admin.

Python 3.10 or newer is required. Installing dependencies requires internet access.
Press Control+C in Terminal to stop the server. Port 8001 avoids another local
project running on port 8000. To choose another port from Terminal:

```sh
PORT=8002 ./start_server.command
```

## Create your first administrator

From this project directory, run:

```sh
.venv/bin/python manage.py createsuperuser
```

Enter your email, display name, and password when prompted. Then sign in at
http://127.0.0.1:8001/admin/. No default credentials are included.

## Models and roles

All people use `accounts.User`, built on Django's `AbstractBaseUser` and
`PermissionsMixin`. Django's default concrete User cannot satisfy the requested
unique email login, display name, and blocking fields without customization.
We reuse Django's password hashing, authentication, sessions, groups, permissions,
and admin rather than creating separate models for each role.

| Role | Representation | Access |
| --- | --- | --- |
| Superuser | `is_superuser=True`, `is_staff=True` | Full administration, including users, teams, groups, and lead assignments |
| Team Lead | Staff user with `team` and `is_team_lead=True` | Assign unassigned staff to own team and remove ordinary members from own team |
| Team Member | Staff user with `team` | Permissions inherited from the team's assigned Django groups |
| Customer | `is_staff=False`, no team | Can authenticate when active and unblocked; cannot enter Admin |

The requested user fields are `id` (BigAutoField), `email` (unique EmailField),
`name` (CharField, 200), `password` (Django password hash), `is_staff`, `is_active`,
`is_blocked`, `is_superuser`, and `created_at`. Email login and uniqueness are
case insensitive. The model also includes `team`, `is_team_lead`, and Django's
inherited `last_login`, `groups`, and `user_permissions` fields.

`teams.Team` has a unique name and assigned Django groups. Each staff member may
belong to one team; a team may have multiple leads. Staff without a team are
available for assignment and have no team permissions. Leads cannot move members
between teams, manage other leads, create accounts, change passwords, or edit
status, permissions, or groups. Only superusers can do those administrative tasks.
Leads manage membership in Admin's Users section by changing the Team field.

The authentication backend reads permissions directly from the team's groups;
there is no copying of groups onto users. Direct user group/permission grants
inherited from PermissionsMixin are intentionally unused and hidden in Admin.
Group permission grants do not override the administrative restrictions above.
Future app views should check `user.has_perm(...)`; row-level access must be
scoped explicitly, as done in the teams/accounts admin. Django model permissions
alone do not enforce ownership of individual records.

`is_blocked` applies to customers and prevents authentication, including reuse of
existing sessions. Use `is_active=False` to deactivate staff. Deleting a team
with members is prevented; reassign its members first.

## Project layout

```text
config/             Project settings and URL routing
accounts/           Custom User, manager, forms, admin, migrations, tests
teams/
    models.py       Team and assigned Django groups
    permissions.py  Team permission backend and membership authorization
    services.py     Membership changes with authorization and transactions
    admin.py        Team/group administration
    migrations/
    tests.py
start_server.command
```

The former empty `backend` app was removed: Django does not require an app with
that name. `config` remains the project configuration package.

## Checks

Install development dependencies and Chromium once before running tests:

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m playwright install chromium
```

The single Playwright smoke test opens the homepage in headless Chromium and
checks that the Admin login form appears. Django starts and stops a temporary
test server automatically; no running development server is needed.

```sh
.venv/bin/python manage.py test accounts.test_browser
```

Run the project checks and full test suite (including the browser test):

```sh
.venv/bin/python manage.py check
.venv/bin/python manage.py test accounts teams
.venv/bin/python manage.py makemigrations --check --dry-run
```

The initial database contained no users, groups, sessions, or admin log entries.
It was backed up to `db.sqlite3.before-custom-user.bak` before initializing the
custom user schema. Future databases should be created using the migrations.
Do not swap `AUTH_USER_MODEL` in a populated database without a data migration plan.

This configuration uses Django development settings and the development server.
