# Team access for Django admin

Every staff permission change originally needed a superuser. Groups already described the work, but superusers still assigned those groups to individual people.
The assignment asks team leads to take over membership decisions. I kept superusers responsible for the permissions that membership provides.

I built this slice with Django 5.2, PostgreSQL, and the Django admin interface.
The four-day limit shaped the scope: team access, action history, and a way to check the switch from existing grants.
All sample accounts use fictional data.

## Design: moving access to the team

![Team permissions flow: Alice belongs to active Team Alpha; the custom backend reads its linked Django Groups to determine access. Superusers configure team groups; leads manage membership.](docs/images/team-permissions.svg)

### Keeping the shared account table

The starting model puts customers and staff in one table. I kept that structure to follow the assignment and reuse Django authentication.
The custom `User` model uses `AbstractBaseUser` and `PermissionsMixin`.
The `Customer` and `StaffMembership` proxy models give the two account types separate admin interfaces without separate tables.
I used required first and last names instead of the seed model's optional `name` field.

This choice keeps the implementation small, but the shared table needs strict access controls.
A customer must not become staff through an ordinary customer edit.
Separate tables would make that boundary clearer, but they would also need additional identity and authentication rules.

### Giving leads a limited responsibility

I put the team link on the staff account. This allows one team per person and permits an unassigned account.
Customers cannot belong to teams. Each team has a unique name, a description, an active state, and permission groups.

| Responsibility | Access rule |
| --- | --- |
| Superuser | A superuser creates teams, links existing groups, and assigns the lead mark. |
| Lead | A lead can then add unassigned staff to their own active team or remove ordinary members. |
| Lead restrictions | The lead cannot edit account details, change team permissions, or take members from another team. |
| Protected memberships | I also prevent leads from changing their own membership or the membership of another lead or superuser. |

Staff can browse all teams and the All Staff directory. The My Team view filters
the directory to their own team. Team detail pages list members and link to their
membership pages. Leads can assign unassigned staff to their own active team.
Leads of active teams can block and unblock customers, ordinary staff in their own
team, and unassigned staff without additional group grants. Ordinary employees need
separate customer or staff blocking and unblocking permissions from their active
team. Staff permissions apply only to ordinary staff in their own team and unassigned
staff. Leads and employees cannot block staff belonging to another team, even with
group permissions. Other leads and superusers remain protected.

These limits keep a membership decision from becoming a way to change administrative authority.

### Making membership determine access

Keeping direct grants active would leave two sources of staff permissions.
Removing someone from a team could then leave access through an old personal assignment.
I chose one source: the groups of the staff member's active team.
Direct user permissions and direct user group assignments no longer grant access. Active superusers keep full access.
Blocked accounts cannot sign in.

This rule requires a custom permission backend in place of Django's normal group lookup.
Permission results can be reused within one read request. Write operations check current access, and later requests load current permissions.
Authorization failures produce structured records on stderr.

Deactivating a team removes its permissions while keeping its membership and group links.
Its leads also lose membership management access. Activating the team restores the retained permissions.
I chose this behavior so that a temporary suspension does not require the team to be rebuilt.
Restoring access without another approval remains a product question.

### Preserving the team behind an action

A current team link cannot explain an old action after a staff member moves teams.
I therefore store the actor ID, email, and team name in each new `auditlog.LogEntry`.
The record also stores the time, action, and target object.
Later account edits, team changes, and account deletion do not change these values.

The object History page uses these records. A staff profile also shows team transitions and changes to the lead mark.
Management commands export staff activity, object history, and history for a selected period in JSON or CSV.

Old Django admin records present a different problem: the source did not record historical teams or reliable historical email values.
The import keeps those values unknown and retains the email found at import time as separate evidence.
Using the current team as an old team label would give a false account of the action.

## Rollout plan

Existing staff already have access through direct groups. Moving them to teams can change that access in both directions.
A missing team permission can stop necessary work. A shared team grant can give another member more access than intended.
I therefore treat the switch as a separate rollout with a permission review.

The preflight command compares legacy staff grants with the permissions of each active team.
It includes inactive staff because those accounts can return to service later.
It reports both missing and newly gained permissions per staff member.
It excludes superusers from difference reports because they retain full access. Customers are also outside this check.

A successful check covers the database state at that moment.
Permission changes must stop during the final check and cutover.
The deployment must keep the old permission behavior until that point.
The repository does not automate this deployment stage.

The rollout procedure is:

1. Identify the source database and its migration state.
2. Stop permission and membership changes during the final cutover.
3. Stop other database writers before restoring a backup or importing data.
4. Make a consistent backup. Test database restoration before cutover.
5. Prepare a database copy through `accounts.0009` and `teams.0003`.
6. Review team membership and group permissions on that copy.
7. Run the preflight command:

   ```sh
   python manage.py check_team_cutover
   ```

8. Review `affected_staff` for losses and `permission_increases` for gains. Correct membership or grants where needed. Losses cannot be approved.
9. If every increase is intended, explicitly approve the report as described below, then repeat the check until it returns exit status 0.
10. Repeat the procedure on the final database while permission changes remain stopped.
11. Apply the remaining migrations. Activate the team permission backend.
12. Check representative staff accounts, lead operations, and superuser access.
13. Compare account counts, memberships, and permission sets with the saved evidence.
14. Resume service only when the checks are satisfactory.

Use `--database ALIAS` to select another configured database.
The preflight command reads data and prints a JSON report.
Exit status 1 means there are losses or unapproved increases. Exit status 0 means
there are no losses and any increases have approval for the current state.
`safe_to_clear_legacy_grants` describes loss coverage only; `ready_for_cutover` includes approval.
Inactive staff are included. Superusers and customers are excluded from difference reports.

After reviewing every listed increase, copy the report's `approval_fingerprint`:

```sh
export TEAM_CUTOVER_APPROVAL='<approval_fingerprint from the reviewed report>'
python manage.py check_team_cutover
python manage.py migrate
unset TEAM_CUTOVER_APPROVAL
```

The fingerprint covers the database alias, staff membership and role state, direct and
team grants, and permission labels. Changes invalidate approval and require a fresh report
and review. Approval never overrides losses. Keep permission and membership writes stopped
throughout cutover; the fingerprint does not lock concurrent writers.
The environment variable records an operator's explicit decision; it is not an authenticated
sign-off or a durable approval audit log. Save the reviewed JSON report with rollout evidence.
For Docker, pass the value explicitly to both commands with
`docker compose run --rm -e TEAM_CUTOVER_APPROVAL production python manage.py ...`
(or `staging` for that database).

A team grant affects every member. Review reported access increases before approving a cutover.
Do not copy all missing grants to a shared team without review.

Migration `accounts.0010` saves legacy access evidence and clears direct staff grants.
Before writing snapshots or clearing grants, the migration independently checks current team coverage.
It stops with affected account IDs and emails if any non-superuser staff member would lose
a direct or group permission, including inactive staff. Grants remain intact and the migration
remains unapplied. Run the preflight command, review membership and team grants, and retry.
The migration also blocks unapproved permission increases and rechecks the fingerprint
before making changes. It does not automatically broaden permissions or change membership.
The preflight command refuses a database where `0010` has already run.
Use a copy from before cutover to inspect legacy grants.

If validation fails, stop writes and restore the backup with the previous application version.
The access snapshot is evidence. It is not an automatic rollback procedure.
Keep the backup until the rollout review is complete.

## Trade-offs: where I limited the solution

### Choosing which reads belong in history

| History scope | Recorded behavior |
| --- | --- |
| Object actions | Object changes, protected operations, exports, and successful object detail reads. |
| List access | One `LIST_VIEW` per successful application list GET, including searches, filters, sorting, and pagination. |
| Excluded | Audit list/detail/history reads, dashboard navigation, and failed requests. Authorization failures go separately to stderr. |

List events use the existing `LogEntry` table. They store actor ID, email and team
snapshots, timestamp, resource, whether search was used, applied admin filter names,
and the number of rows displayed on that page. Search text, filter values, cursor
values, and result IDs are not stored. A combined search/filter request creates one
event, not one event per returned customer. The row count uses the loaded page;
logging does not issue a total-match count.

List events have no object ID. Staff activity and period exports include them;
individual object history does not. Audit browsing stays silent to avoid generating
more events while reviewing existing events. Failed rendering creates no successful
list event. If the required audit write fails, the request fails rather than silently
returning an unrecorded successful read.

This keeps requirement 9's read logging useful without a separate table or logging
service. The metadata records a requested page, not proof that every row was inspected,
and cannot reconstruct the exact query or result set. The product owner must confirm
whether this level of evidence is sufficient.

### Proposed retention approach (not implemented)

Retain `LIST_VIEW` events for 30 days and other audit events, including profile reads,
changes, membership decisions, blocks, and exports, for two years. These are proposed
periods for product-owner approval, not current automatic deletion rules.

The intended production implementation is one daily management command that deletes
expired rows in small batches using event type and timestamp. Shorter list retention
limits navigation volume; longer retention preserves individual action evidence.
The same table keeps storage and exports simple. Cleanup and scheduling are outside
this assignment slice: all events currently remain until explicitly removed. Backup
expiration must also match the approved retention policy; deleting live rows does not
remove backup copies.

### Keeping local setup small without claiming production scale

PostgreSQL runs as a separate Docker service for each environment.
This setup does not demonstrate operation with tens of millions of customers or concurrent production traffic.

The customer list is a busy page, so I replaced full counts and large offsets with bounded cursor navigation by email.
Team data is loaded with staff records where needed. Permission checks use team groups and request caching.
Search and audit history still need production query measurements and suitable indexes.
A working local slice cannot establish production response times.

### Keeping the remaining risks visible

The migration blocks cutover when legacy grants are missing from active teams, even if the manual preflight was skipped.
Permission increases require explicit approval of the reviewed state.
Careless approval or copying missing grants can still give whole teams excessive access.
The operator must review both losses and increases, then keep assignments unchanged until cutover completes.

Admin writes and their action records use transactions where implemented.
Direct model changes outside the admin or membership service do not automatically create action records.
The audit table also has no external tamper protection or retention policy.
Those limits matter if the history later becomes compliance evidence.

Within the four-day assignment, I prioritized access rules, history, and rollout checks.
I left out CI/CD, Kubernetes, additional frontend APIs, and external monitoring services.
Automatic access reconciliation, automatic rollback, and production load testing also remain outside the slice.
The Docker setup supports local review. Public hosting and HTTPS configuration need separate work.

## Assumptions

| Area | Assumption |
| --- | --- |
| Membership | A staff account can remain unassigned and have no team permissions. |
| Leadership | A team can have more than one lead. |
| Staff accounts | Leads can add existing unassigned staff and create staff accounts in their own team. Superusers can also create staff accounts. Creation and team assignment are logged. |
| Transfers | Only superusers can transfer staff directly between teams. |
| Lead removal | Leads cannot remove themselves or another lead. |
| Team activation | Team activation restores the retained group permissions. |
| Historical teams | Unknown historical teams must remain unknown. |
| Read audit scope | Object detail reads and one event per application list request meet the selected read audit scope. |
| Export dates | Export dates use UTC. Both boundary dates are included. |
| Export access | Export commands run under operator control with database access. |

## Questions for the product owner

| # | Question |
| --- | --- |
| 1 | Are list metadata and object reads sufficient, without storing exact searches or result IDs? |
| 2 | Is there a reliable source of historical team membership and actor email? |
| 3 | Where is the source database, and which migration state does it use? |
| 4 | Who approves permission increases when legacy grants differ within a team? |
| 5 | Can leads remove other leads? |
| 6 | Should team activation restore access without another approval? |
| 7 | Who can read/export activity? Approve 30 days for list events and two years for other events? |
| 8 | What response time and concurrent traffic must the customer pages support? |

## Run the project

### Start with the macOS launcher

Install Docker Engine and Docker Compose v2.
For a complete local staging demo, run:

```sh
./start_server.command --staging
```

The launcher starts an available Docker engine, creates missing secrets, builds
the image, and initializes an empty staging database with **7 staff accounts,
including 1 superuser, and 5,000 customers**. It then starts staging at
http://localhost:4343/admin/.

| Account | Password | Role |
| --- | --- | --- |
| `admin@example.com` | `admin` | Superuser |
| `tyler.durden@fightclub.example` | `staging-demo` | Tech Support lead |
| `robert.paulson@fightclub.example` | `staging-demo` | Tech Support staff |
| `angel.face@fightclub.example` | `staging-demo` | Tech Support staff |
| `narrator@fightclub.example` | `staging-demo` | Operations Team lead |
| `richard.chesler@fightclub.example` | `staging-demo` | Operations Team staff |
| `lou@fightclub.example` | `staging-demo` | Operations Team staff |

Customers use `customer00001@staging.example` through
`customer05000@staging.example`. They have names and unusable passwords.
Staff permissions come from the two teams' groups. Use demo credentials only
in local staging.

The one-time setup records completion. Relaunching does not reset passwords,
roles, team permissions, account edits, or deletions. An existing populated
staging database is preserved rather than replaced with the demo.
An existing database with pending migrations stops setup and requires the
manual rollout procedure. Setup refuses production.

For an empty database only, setup applies schema without the historical staging
samples, then creates the current roster. There are no legacy grants to approve
on that empty database. Historical migrations remain unchanged for existing
rollouts. Running ordinary staging migrations directly is the legacy seed path;
use `setup_staging` for the seven-staff demo.

Double-clicking `start_server.command`, or running it without arguments, starts
both environments and also prepares fresh staging. Initialize production manually
before using that mode. The launcher preserves configuration and existing data.
Containers keep running after it closes.
If the selected apps and their databases are already running and healthy, rerunning
the launcher shows their URLs and management commands without rebuilding or seeding.
To rebuild, run `docker compose down --remove-orphans` from this directory, then
run the launcher again. This preserves database volumes. Use `docker compose stop`
to stop containers without removing them. If a port is occupied by another container,
use `docker ps` to identify it, or change `PRODUCTION_PORT` / `STAGING_PORT` in `.env`.

### Start Docker manually

1. Copy the example configuration:

   ```sh
   cp .env.example .env
   ```

2. Generate a secret:

   ```sh
   python3 -c 'import secrets; print(secrets.token_urlsafe(50))'
   ```

3. Set `DJANGO_SECRET_KEY` in `.env` to the generated value.
4. Generate a second value. Set `STAGING_SECRET_KEY` to that value.
5. Generate separate values for `POSTGRES_PASSWORD`, `STAGING_POSTGRES_PASSWORD`,
   `POSTGRES_ADMIN_PASSWORD`, and `STAGING_POSTGRES_ADMIN_PASSWORD` in `.env`.
6. Initialize fresh databases and start the services:

   ```sh
   docker compose build
   docker compose run --rm production python manage.py migrate
   docker compose run --rm staging python manage.py setup_staging
   docker compose run --rm production python manage.py createsuperuser
   docker compose up -d --remove-orphans
   ```

| Service | Admin URL | Debug mode | Fresh database accounts |
| --- | --- | --- | --- |
| Production | http://localhost:4242/admin/ | Off | No sample accounts |
| Staging | http://localhost:4343/admin/ | On | 7 staff and 5,000 customers |

The staging credentials and roster are listed above. Setup preserves later edits.

Staging mounts the checkout read-only and runs Django's development server with
automatic code and browser reloading. Save Python, template, or static-file edits
and the active browser tab refreshes automatically. After enabling this setup,
run `docker compose up -d --build --no-deps staging` once and reload the open page
once to connect the browser reloader. Dependency changes still require rebuilding;
schema changes still require running migrations explicitly. Production continues
to run the code built into its image under Gunicorn.

Each service has its own database volume, secret, and browser cookies.
Django connects as `slanberg`, a database owner without PostgreSQL superuser,
role creation, database creation, replication, or row-security bypass privileges.
The separate `postgres` administrator uses the environment's admin password.
The database initialization script creates this separation only for fresh volumes.
Existing volumes require an explicit role/database upgrade or a verified export
and import into a fresh volume; rebuilding an image does not change stored roles,
database names, or passwords.

The Compose project name is explicitly `slanberg`, so generated resource names
also use the app name. Volumes from an older Compose project remain under that
project's name and are not automatically attached to this one. Locate them with
`docker volume ls` and export with the matching previous configuration.
Keep old volumes until the new database is validated.
Do not delete volumes to resolve credential or naming mismatches.
`PRODUCTION_PORT` and `STAGING_PORT` select the local ports.
Compose sets `APP_ENV` for each service.
Old `.env` values for `APP_ENV` and `PORT` do not select a service.

Docker binds the ports to localhost.
Production uses Gunicorn with one worker and WhiteNoise for static files;
staging uses `runserver` with live static files. Both run as UID/GID 10001.
Application logs use stdout and stderr.
The health check tests TCP access. It does not test database readiness.
Container startup does not apply migrations.

### Run without Docker

Use a Python version supported by the pinned Django release.
Run these commands from the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
export POSTGRES_DB=slanberg_staging POSTGRES_USER=slanberg
export POSTGRES_PASSWORD='<your database password>' POSTGRES_HOST=localhost
# Start a local PostgreSQL server and create this database first.
python manage.py setup_staging
python manage.py runserver
```

Local commands use staging unless `APP_ENV` selects production.
Use `setup_staging` for a fresh demo. Existing databases with pending migrations
must follow the rollout plan; setup never approves existing permission changes.
Production requires `DJANGO_SECRET_KEY` and suitable `DJANGO_ALLOWED_HOSTS` values.

## Run the tests

### GitHub Actions

The `Tests` workflow in `.github/workflows/tests.yml` runs the full Django and
browser test suite on every push and pull request. You can also start it manually
from the repository's Actions tab. Local commits run after you push them to GitHub.

The workflow uses the dedicated test containers described below and requires no
repository secrets. It shows database logs when a run fails and cleans up the test
containers after each run. Open the Actions tab or the pull request checks to see
the results.

### Dedicated test containers

Run the full suite, including browser tests, with Docker Compose:

```sh
docker compose -f compose.test.yaml run --build --rm test
```

If Compose is installed as a standalone command, use `docker-compose` in place
of `docker compose` in these commands.

This separate Compose project requires no `.env` file, local PostgreSQL installation,
or application secrets. It builds a test runner with development dependencies,
Chromium, and PostgreSQL 17 client tools. PostgreSQL 17 runs in `test_db` without a
published host port. The runner connects through a test role with `CREATEDB`
and no superuser privileges.
The fixed credentials are for this isolated test environment only.
The runner uses `tests.settings`: production behavior with unhashed static asset
URLs so Django’s live test server can serve CSS and JavaScript for browser tests.

The database uses temporary storage. It remains available between test runs until
its container stops; stopping it discards all database data. Django creates and
removes its own test database during each normal run. Do not run simultaneous
suites against the same Compose project; use a different `-p` project name for each.

Pass test labels and Django options directly to the runner:

```sh
docker compose -f compose.test.yaml run --build --rm test tests.teams.test_lead_admin
docker compose -f compose.test.yaml run --build --rm test --exclude-tag=browser
docker compose -f compose.test.yaml run --build --rm test --tag=browser
```

Stop and remove the test database and network when finished:

```sh
docker compose -f compose.test.yaml down
```

For CI, use the test runner's exit status and always run the cleanup command,
including after a failed test run. Staging and production use the separate
`compose.yaml` project.

### Local test execution

All project tests and test helpers are in `tests/`.
See [the test guide](tests/README.md) for a behavior map and maintenance conventions.
Install the development dependencies and Playwright Chromium as shown above.
Use production settings for the disposable test database to avoid staging seed grants.
Dedicated staging migration tests explicitly approve their seeded fixture access.
Migration scenarios use disposable PostgreSQL databases for historical migrations
and cutover checks. The transfer scenario exports and imports PostgreSQL data, checking
account IDs, passwords, team grants, blocked state, history, and sequence resets.
Run the full suite:

```sh
APP_ENV=production DJANGO_SECRET_KEY=test-only-secret python manage.py test
```

Run one app's tests:

```sh
APP_ENV=production DJANGO_SECRET_KEY=test-only-secret python manage.py test tests.accounts
APP_ENV=production DJANGO_SECRET_KEY=test-only-secret python manage.py test tests.teams
APP_ENV=production DJANGO_SECRET_KEY=test-only-secret python manage.py test tests.auditlog
```

Run server-side scenarios or real browser journeys separately:

```sh
APP_ENV=production DJANGO_SECRET_KEY=test-only-secret python manage.py test --exclude-tag=browser
APP_ENV=production DJANGO_SECRET_KEY=test-only-secret python manage.py test --tag=browser
```

Browser tests require Playwright Chromium and permission to start a local server.
The runtime Docker image excludes browser test dependencies.
The default full-suite command includes both groups.
Use `--verbosity 2` to see each behavior's scenario name.

## Export history

Run these examples in the configured application environment:

```sh
python manage.py export_staff_activity --email operator@example.com --format json --output staff.json
python manage.py export_object_history --object-type accounts.user --object-id 42 --format csv --output object.csv
python manage.py export_history_by_period --start 2026-12-01 --end 2026-12-07 --format json --output period.json
```

Omit `--output` to write to stdout.
Staff activity uses the email recorded at the time of the action.
An email change can require separate exports for each historical email.

## Database operations

The application and all tests require PostgreSQL. Other database backends are not supported.
Configure connections with `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`,
`POSTGRES_HOST`, and `POSTGRES_PORT`.

### Logs and checks

```sh
docker compose logs -f production
docker compose exec production python manage.py check
```

After code changes, build the image and review pending migrations.
Apply approved migrations before starting the new service version.

### Backup and restore

Use PostgreSQL's native backup tools:

```sh
docker compose exec -T production_db pg_dump -U slanberg -d slanberg_production -Fc > production.dump
```

To restore into an empty database with the matching application version, stop the
application and keep other writers stopped:

```sh
docker compose stop production
docker compose exec -T production_db pg_restore -U slanberg -d slanberg_production --exit-on-error < production.dump
# Validate the restored data before restarting.
docker compose up -d production
```

Use `staging_db` and `slanberg_staging` for staging operations.
Production uses `production_postgres`; staging uses `staging_postgres`.
`docker compose down` preserves volumes; `docker compose down -v` deletes them.
Keep independent backup copies and the same Compose project name.
Local commands read PostgreSQL connection values from environment variables, not `.env`.
Docker Compose reads `.env` automatically. The database role used for tests must
have permission to create test databases. Use a separate test-only role with
`CREATEDB` on an isolated local PostgreSQL instance; the runtime `slanberg` role
deliberately lacks that privilege. Do not grant it database-creation privileges
on production to run tests.

## Documentation terms

This document follows the ASD-STE100 approach to short sentences, direct instructions, and consistent terms.
Software identifiers and product names are technical terms.
See the [official ASD-STE100 specification](https://www.asd-ste100.org/assets/files/ASD-STE100_ISSUE9.pdf).

| Term | Meaning |
| --- | --- |
| Cutover | The switch from direct staff grants to team permissions. |
| Grant | An assigned permission. |
| Lead | A staff member authorized to manage membership of their own team. |
| Preflight | The access check before cutover. |
| Proxy model | A Django model with a separate interface that uses an existing table. |
| Superuser | An account with full administrative access. |
