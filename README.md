# Django users and teams

Django 5.2 project using separate SQLite databases for staging and production, email authentication, and Django Admin.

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

## Environments

`APP_ENV=staging` (the default) uses `db.staging.sqlite3` with debug enabled.
`APP_ENV=production` uses `db.production.sqlite3` with debug disabled. Invalid
values fail at startup. Both environments use the same application code.
The existing `db.sqlite3` is left untouched and is no longer used automatically.

For staging:

```sh
APP_ENV=staging .venv/bin/python manage.py migrate
APP_ENV=staging ./start_server.command
```

For production, set a private secret key and your actual host names in the process
environment before running commands:

```sh
export APP_ENV=production
export DJANGO_SECRET_KEY='replace-with-a-private-random-secret'
export DJANGO_ALLOWED_HOSTS='your-domain.example'
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
```

Use these same environment variables with your production WSGI/ASGI server.
`start_server.command` runs Django's development server for local use only.
A fresh production database contains no sample users or teams. Environment
selection does not remove data from databases that already contain users.

## Staging users and teams

In staging only, running `.venv/bin/python manage.py migrate` automatically creates seven users
and two teams. Each team is linked to its sample group: **Tech Support Agents**
and **Operations Coordinators**, respectively. Both groups grant `accounts.view_user` and `teams.view_team`; Operations
also grants `admin.view_logentry` for audit review. Existing Admin restrictions
still apply: these grants do not unlock the restricted Users or audit-log screens.
users receive no direct group assignments. Production receives no sample groups.
One administrator plus two leads and four members totals seven.

| Role | Name | Email | Team |
| --- | --- | --- | --- |
| Administrator | Marla Singer | marla.singer@fightclub.example | — |
| Lead | Tyler Durden | tyler.durden@fightclub.example | Tech Support |
| Member | Robert Paulson | robert.paulson@fightclub.example | Tech Support |
| Member | Angel Face | angel.face@fightclub.example | Tech Support |
| Lead | Edward Norton | narrator@fightclub.example | Operations Team |
| Member | Richard Chesler | richard.chesler@fightclub.example | Operations Team |
| Member | Raymond Hessel | lou@fightclub.example | Operations Team |

These accounts start with unusable passwords. Set a password for each account
you want to sign in with, for example:

```sh
.venv/bin/python manage.py changepassword marla.singer@fightclub.example
```

The data migration preserves existing users with matching emails (case
insensitive) and teams with matching names. A follow-up migration assigns the
Narrator to lead Operations Team and makes Marla Singer the administrator, preserving
their passwords and other account details. The next migration splits display
names into required first and last names, renames the Operations Team lead to Edward
Norton and Lou to Raymond Hessel, and preserves their login emails. Existing
single-word names receive `Unknown` as the last name; edit it in Admin. Rolling back these migrations keeps the data to
avoid deleting accounts that may have been used or edited.

## Create an additional administrator

From this project directory, run:

```sh
.venv/bin/python manage.py createsuperuser
```

Enter your email, first name, last name, and password when prompted. Then sign in at
http://127.0.0.1:8001/admin/. No default credentials are included.

## Models and roles

All people use `accounts.User`, built on Django's `AbstractBaseUser` and
`PermissionsMixin`. Django's default concrete User cannot satisfy the requested
unique email login, required first and last names, and blocking fields without customization.
We reuse Django's password hashing, authentication, sessions, groups, permissions,
and admin rather than creating separate models for each role.

| Role | Representation | Access |
| --- | --- | --- |
| Superuser | `is_superuser=True`, `is_staff=True` | Full administration, including users, teams, groups, and lead assignments |
| Team Lead | Staff user with `team` and `is_team_lead=True` | Assign unassigned staff to own team and remove ordinary members from own team |
| Team Member | Staff user with `team` | Active team group permissions only |
| Customer | `is_staff=False`, no team | Can authenticate when active and unblocked; cannot enter Admin |

The requested user fields are `id` (BigAutoField), `email` (unique EmailField),
`first_name` and `last_name` (required CharFields, 200 each), `password` (Django password hash), `is_staff`, `is_active`,
`is_blocked`, `is_superuser`, and `created_at`. Email login and uniqueness are
case insensitive. The model also includes `team`, `is_team_lead`, and Django's
inherited `last_login`, `groups`, and `user_permissions` fields.

`teams.Team` has a unique name, an optional description, and assigned Django groups.
Only superusers can create teams or edit their names and descriptions in Admin.
Each staff member may
belong to one team; a team may have multiple leads. Staff without a team are
available for assignment and have no permissions. Leads cannot move members
between teams, manage other leads, create staff accounts, change passwords, or edit
staff status, permissions, or groups. Only superusers can do those administrative tasks.
Leads manage membership in Admin's Staff memberships section by changing only the Team field.
The full Users editor is restricted to superusers, regardless of `change_user`.
The separate Customers section uses the `accounts.view_customer`, `add_customer`,
`change_customer`, and `delete_customer` permissions assigned through team groups.
Customer forms expose names, email, activation, and read-only blocked status. Newly created
customers have unusable passwords; credential management remains with superusers.
Customer URLs never expose staff records. Membership access is based on the lead
role and active team, independently of customer permissions.

The authentication backend reads permissions exclusively from active team groups.
Direct `groups` and `user_permissions` fields inherited from Django remain in the
schema for compatibility but are excluded from account forms and ignored by
permission checks, asynchronous checks, and `with_perm()` lookups. Superusers
retain full access. No personal-grant editing UI is provided.

### Team-only cutover

Back up the database and retain the previous application release. Stop staff
traffic, background writers, and permission/membership changes throughout the
cutover. Deploy the new code without serving requests, then run:

```sh
.venv/bin/python manage.py migrate
```

Migration `0007` preserves old direct-group grants as personal grants. Migration
`0010` snapshots and clears legacy direct staff assignments without reconciling
access. Already-applied migrations are not rewritten.

Existing teams, group permissions, memberships, and lead marks stay unchanged.
Personal grant differences and inactive teams do not block migration. Unassigned
staff remain unassigned. Customers are unchanged. Only active team group grants
provide staff access after cutover; legacy personal grants are no longer effective.
Review access changes in the dry run and handle any reconciliation separately.

`accounts.LegacyAccessSnapshot` stores each staff account's original team, lead
mark, direct groups, personal grants, and effective permission IDs. It is not
registered in Admin or used for authorization; restrict database access as for
other sensitive access records. It is cutover evidence, not an automatic rollback
mechanism. Migration `0010` is irreversible. If cutover fails, retain the previous
release; after a successful cutover, rollback requires the database backup and
matching previous release, with subsequent writes reconciled before restoration.

Verify representative staff workflows before reopening traffic. Migration
completion does not establish that every admin view honors team permissions;
assign the new customer permissions explicitly to the teams that need them.
Removing membership or deactivating a team now revokes all team-derived rights.

`is_blocked` applies to all account types and prevents authentication, including
reuse of existing sessions. Block/unblock commands enforce the role hierarchy. Deleting a team
with members is prevented; reassign its members first.

Deactivating a team immediately revokes permissions inherited through its groups
and its leads’ team management access, including in existing sessions. Memberships
and group assignments remain available for reactivation. Historical audit team
names remain unchanged. Independent superuser access is unaffected.

## Admin action history

Superusers can open **Administration → Log entries** in Django Admin
(`/admin/auditlog/logentry/`). The read-only list shows the time, acting staff
email, historical team name, action, object type, and object. Search by email,
team name, or object, filter by action, date, or team, and open an entry for its
details. The existing object History links and Recent actions panel use these
same permanent records.

Opening an audit entry does not create a VIEW event. Views of application
objects continue to be recorded.

The authoritative model is `auditlog.LogEntry`, with these value fields:
`user_email`, nullable `team_name`, `action`, `object_repr`, nullable `object_id`,
JSON `changes`, and `created_at`. It has no foreign keys. Object type is stored
as a string inside `changes`, so object IDs remain distinguishable across models
without linking to mutable content types. Exporting requires no joins.

Actor email and team are frozen before the action changes application data.
Renaming, moving, or deleting a user or team never updates earlier snapshots;
deleting the affected object never removes its history. Actors without a team
have a null `team_name`.

A data migration copies existing Django admin logs, preserving actions, affected
objects, timestamps, and original messages. Those rows show **Not recorded** for
historical email and null for historical team: those values were never captured.
The currently known email is retained only in migration details, explicitly
labeled `actor_email_at_import`. Legacy records remain independent after their
original users or objects are deleted. The import migration is irreversible to
avoid discarding historical records on rollback. Django's built-in log table is
no longer written to or used by the audit screens.

The following explicit actions are recorded:

- Teams: `CREATE`, `UPDATE` (name or description), `DEACTIVATE`,
  `LINK_GROUP`, and `UNLINK_GROUP` (one entry per affected group).
- Membership: `ADD_MEMBER`, `REMOVE_MEMBER`, `ASSIGN_LEAD`, and `REMOVE_LEAD`.
  Moving between teams records removal from the old team and addition to the new
  team. Membership-only edits do not also record `UPDATE`.
- Staff: `VIEW` when an authorized user successfully opens a staff profile,
  `UPDATE` for other profile edits (including password changes), and `ACTIVATE`
  or `DEACTIVATE` for account status changes. Password values and hashes are
  never included in the log.
- Superuser object history: `VIEW` for successful individual detail/change pages
  across every currently registered model (users, teams, groups, and log entries),
  `CREATE` for successful additions, `UPDATE` for changed saves, and `DELETE`
  for successful deletions. Bulk deletion records one entry per selected object.
  The log-entry admin remains read-only; opening an entry records just one `VIEW`
  and does not recursively log the creation of that audit record.

Each applicable event produces one entry, so a save that changes both a profile
name and its membership produces separate `UPDATE` and membership entries.
Specific membership, lead, activation, deactivation, and group-link events take
precedence over a generic `UPDATE` for the same change; they are not duplicated.
Unchanged saves, invalid forms, denied requests, changelists, searches, filters,
pagination, object-history lists, delete confirmations, login, static requests,
and ordinary automated model operations produce no entries.
The membership service records explicitly authorized membership commands, too.
Write events share the business operation's transaction and roll back with it.
Deletion of the acting account, individually or in a bulk action, also preserves
all audit entries because snapshots have no relationship to that account.

Teams have an **Is active** checkbox. Clearing it records `DEACTIVATE` and only
marks the team inactive; it does not change membership or permissions. Re-enabling
a team records a generic `UPDATE`, with no separate team `ACTIVATE` event.

Run the focused audit scenarios with:

```sh
.venv/bin/python manage.py test auditlog teams.test_audit
```

## Audit exports

On **Administration → Log entries**, use the **Filter activity** panel:

- **Person** searches historical actor emails, with current names shown when available.
  This is the person who performed the action, rather than the affected person.
- **Action** offers readable choices such as Viewed, Created, and Updated.
- **Date** offers Any time, Today, Last 7 days, This month, and Custom range.
  Custom ranges include both entire dates in UTC.
- **More filters** expands Team, Record category, and **Log ID** for finding
  one exact audit entry. Each entry’s unique Log ID appears in the list and
  details views and can also be entered in the main search box.

Select **Apply filters** to update results, remove individual filter chips above
the table, or select **Reset** to clear filters while retaining the text search.
The **Export** menu offers **CSV — for spreadsheets** and **JSON — for integrations**.
Downloads include every matching result, including results beyond the current
page, and respect search and filters. Results remain newest first and downloads
require superuser access. The result summary shows how many activities will be
exported.

The same exports are available as management commands:

```sh
.venv/bin/python manage.py export_staff_activity --email staff@example.com --format csv --output staff.csv
.venv/bin/python manage.py export_object_history --object-type accounts.user --object-id 42 --format json --output object.json
.venv/bin/python manage.py export_history_by_period --start 2026-01-01 --end 2026-01-31 --format csv --output january.csv
```

All commands support `--format json|csv` (default JSON), `--output` (default
stdout), and optional `--start`/`--end` dates; both dates are required for
`export_history_by_period`. Commands operate on the selected environment's
database and require trusted server/terminal access. Historical emails and
object identities remain exportable after application records are deleted.

JSON retains nested changes. CSV has one row per entry with JSON in the
`changes` column; null values become empty cells. Text starting with a spreadsheet
formula prefix is prefixed with an apostrophe in CSV for safe spreadsheet use.
Empty exports produce an empty JSON array or a CSV header. Exports read snapshots
without creating audit entries.

## Project layout

```text
config/             Project settings and URL routing
accounts/           Custom User, manager, forms, admin, migrations, tests
auditlog/           Independent audit snapshots, admin, history templates, migrations, tests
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
.venv/bin/python manage.py test accounts teams auditlog
.venv/bin/python manage.py makemigrations --check --dry-run
```

The initial database contained no users, groups, sessions, or admin log entries.
It was backed up to `db.sqlite3.before-custom-user.bak` before initializing the
custom user schema. Future databases should be created using the migrations.
Do not swap `AUTH_USER_MODEL` in a populated database without a data migration plan.

The launcher uses Django’s development server; production hosting requires a production WSGI/ASGI server and deployment configuration.

Staff profiles include a collapsible **Team history** table in the **Team**
section. It shows the affected user's email, team name and ID, lead status, and
UTC timestamp, newest first. The current membership is also shown above the
history. Transfers and lead changes saved together create one resulting-state
snapshot; unchanged saves create none. The table follows profile access rules,
including team-lead access to their own members and unassigned staff.

Membership snapshots preserve the team ID, team name, and user email as values,
so later renames or deletions do not rewrite history. They are saved in the same
transaction as admin edits and membership commands. Ordinary direct model writes
are not tracked. The rollout migration imports recorded membership audit events
with unknown historical names/lead status where unavailable, then adds a current
membership baseline for existing staff. A baseline's timestamp is its observation
time, not the original joining date. Legacy events remain separate events rather
than inventing groupings for old transfers. Future snapshots capture the complete
result of each membership update.

### Customer operations

Block, unblock, and JSON export require separate team permissions:
`accounts.block_customer`, `accounts.unblock_customer`, `accounts.export_customer`.
Each uses a CSRF-protected POST endpoint. Customer routes remain customer-only;
staff blocking uses the Staff memberships section, while superusers can use Users.

Staff can block/unblock customers with the corresponding customer permission.
Team leads can additionally block/unblock ordinary staff across teams with `accounts.block_staffmembership` / `accounts.unblock_staffmembership`.
Leads cannot block/unblock other leads or themselves.
Only superusers can block/unblock leads or superusers; superusers can target anyone.
The same hierarchy applies to unblocking. Blocked accounts cannot log in or keep
using existing sessions. Blocking does not alter active status or membership.

Open an individual record under Accounts → Customers, Staff memberships, or Users.
The top tools area beside History shows **Block account** when unblocked and
**Unblock account** when blocked, if authorized. Customer pages also offer
**Export customer** with its separate permission. The blocked status is read-only;
changes go through these commands and their audit records.
Block/unblock audit actual state transitions atomically with the change.

The export fields are exactly `id`, `email`, `first_name`, `last_name`,
`is_active`, `is_blocked`, `created_at`, and `last_login`. Dates are ISO 8601
strings; `last_login` may be null. Credentials, grants, and membership are excluded.
Export audit events retain the customer ID and operation, never customer names,
emails, or exported values.

Authorization failures emit one JSON record to stderr through the
`access_denials` logger, including `actor_id` (null for anonymous callers),
`operation`, `target` (null for collection requests), and a fixed `reason` code.
Explicit admin/service failures use `config.access_logging.deny_access`;
otherwise uncaught Django `PermissionDenied` exceptions use the exception
middleware. Both derive the operation from the resolved Django view name,
never the URL query, request body, exception text, credentials, or export data.
Django's duplicate warning is suppressed only after the denial was recorded.
Service calls outside HTTP supply an explicit actor and operation name.
Permission predicates, including `has_perm()`, remain silent.


Customer lists use bounded pages of 100 accounts ordered by email. Next and
Previous links use signed email cursors; search and filters remain applied.
The list does not calculate total counts or offer a show-all option. A partial
email index covers accounts with `is_staff=False` and `is_superuser=False`.

Team activation checks and group permission results are reused only within a
GET, HEAD, or OPTIONS request. Model saves/deletions and membership/group
relationship changes invalidate that request's results. POST requests and the
membership command use fresh authorization checks. Results are discarded at
request completion, so no user-level permission cache delays revocation.
Bulk updates bypass Django signals; code making such changes inside a safe
request must call `teams.request_access.invalidate()` afterward.
