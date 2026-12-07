# Reading and maintaining the tests

Start with the behavior in the file name, then read the test name as a promise.
Each scenario keeps its setup, action, and observable result together. Its docstring
explains which plausible regression it catches.

## Where to look

| Behavior | Tests |
| --- | --- |
| Registration, required names, email identity, passwords | `accounts/test_registration.py` |
| Login, blocked accounts, expired access, admin entry | `accounts/test_login.py` |
| Superuser account creation and password resets | `accounts/test_account_admin.py` |
| Customer editing and protection against privilege escalation | `accounts/test_admin_boundaries.py` |
| Customer block, unblock, export, and audit requirements | `accounts/test_customer_operations.py` |
| Which roles may block which accounts | `accounts/test_blocking_permissions.py` |
| Blocking through the account editor | `accounts/test_blocking_editor.py` |
| Blocking request safety, rollback, and session revocation | `accounts/test_blocking_commands.py` |
| Team grants and revocation | `teams/test_permissions.py` |
| Assigning, transferring, and removing members | `teams/test_membership.py` |
| Lead and superuser admin boundaries | `teams/test_lead_admin.py`, `teams/test_team_admin.py` |
| Team suspension and restored access | `teams/test_deactivation.py` |
| Audit writes, reads, failures, and durable deletion history | `teams/test_audit_*.py` |
| Historical audit snapshots and legacy import | `auditlog/test_models.py` |
| Audit exports, filtering, and download safety | `auditlog/test_exports.py` |
| Automated staging setup, exact demo totals, production refusal, and reruns | `accounts/test_staging_setup.py` |
| Historical staging seed data and preservation of edits | `accounts/test_seed.py` |
| SQLite to PostgreSQL data transfer | `accounts/test_database_transfer.py` |
| Historical account migrations | `accounts/test_identity_migrations.py` |
| Team access migration and preflight | `accounts/test_team_access_migration.py`, `accounts/test_cutover_check.py` |
| Environment settings and startup | `accounts/test_environments.py` |
| Request access caching and bounded customer pagination | `accounts/test_request_performance.py` |
| Staff team history | `accounts/test_team_history.py` |
| Structured access-denial records | `accounts/test_access_logging.py` |
| Real browser journeys | `accounts/test_browser.py`, `auditlog/test_filter_browser.py` |
| Local server launcher | `test_launcher.py` |

## Run a behavior, an app, or the suite

Run these commands from the repository root with the development dependencies installed:

```sh
export APP_ENV=production DJANGO_SECRET_KEY=test-only-secret
# Use an isolated PostgreSQL server and a test-only role with CREATEDB.
export POSTGRES_HOST=localhost POSTGRES_PORT=5432
export POSTGRES_USER=slanberg_tests POSTGRES_PASSWORD='<test role password>'
python manage.py test tests.accounts.test_login --verbosity 2
python manage.py test tests.teams
python manage.py test --exclude-tag=browser
python manage.py test --tag=browser
python manage.py test
```

Use production settings for the disposable test database so initialization does not
introduce staging seed grants that require cutover approval. Dedicated staging migration
scenarios explicitly approve their seed fixtures using a test-only helper.

Historical migration and preflight scenarios create separate, randomly named
PostgreSQL databases when the suite uses PostgreSQL. They drop those databases
when each scenario ends. They use SQLite only when the suite explicitly selects
`DJANGO_DB_ENGINE=sqlite`. The SQLite-to-PostgreSQL transfer scenario requires
PostgreSQL and is skipped in SQLite-only runs.

The full command still includes browser tests. The `browser` tag separates tests
that need Playwright Chromium and permission to start a local HTTP server; it does
not skip them by default. `--verbosity 2` lists individual scenario names.

## Keep new tests simple

- Give each test one behavior. Several assertions can prove the same behavior.
- Show the initial state, perform the action, then assert concrete outcomes.
- Keep assertions in the scenario. Shared fixture arrangement and request helpers
  live in `tests/helpers.py`; do not borrow methods from other test classes.
- Use subtests for examples of the same rule with the same assertions. Split cases
  when their expected behavior differs. Do not calculate expected results with
  nested conditions or mirror production authorization logic.
- Name JSON report fields instead of returning positional lists of booleans.
- Use fixture email addresses that differ from staging seed identities.
- Explain what incorrect behavior a test would catch. Keep product assumptions
  visible; the README still identifies audit scope as a decision needing confirmation.
- Keep all tests and test-only helpers under this directory. File moves must keep
  `python manage.py test` discovery working.
