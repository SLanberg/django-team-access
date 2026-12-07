"""Test setup only; expected outcomes belong in individual scenarios."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.urls import reverse

from auditlog.models import LogEntry
from teams.models import Team

PASSWORD = 'A-real-test-password-719!'
PROJECT = Path(__file__).resolve().parent.parent


def create_account(email='alex@example.com', **fields):
    fields.setdefault('first_name', 'Alex')
    fields.setdefault('last_name', 'Rivera')
    return get_user_model().objects.create_user(email, PASSWORD, **fields)


def run_django(code, *, environment='staging', variables=None, database=None):
    """Use a fresh process so imported settings and ambient environment cannot leak."""
    env = {key: value for key, value in os.environ.items()
           if key not in {'APP_ENV', 'DJANGO_SECRET_KEY', 'DJANGO_ALLOWED_HOSTS',
                          'DJANGO_SETTINGS_MODULE', 'TEAM_CUTOVER_APPROVAL', 'DJANGO_DB_ENGINE',
                          'POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD',
                          'POSTGRES_HOST', 'POSTGRES_PORT'}}
    env['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    if environment is not None:
        env['APP_ENV'] = environment
    env.update(variables or {})
    setup = ''
    if database is not None:
        env.update(database)
        setup = 'import django\n'
        if database['DJANGO_DB_ENGINE'] == 'sqlite':
            sqlite_file = str(Path(database['DJANGO_DATA_DIR']) / 'scenario.sqlite3')
            setup += ('from django.conf import settings\n'
                      f'settings.DATABASES["default"]["NAME"] = {sqlite_file!r}\n')
        setup += 'django.setup()\n'
    return subprocess.run(
        [sys.executable, '-c', setup + code], cwd=PROJECT, env=env,
        capture_output=True, text=True, timeout=60,
    )


@contextmanager
def temporary_database(*, engine=None):
    """Use the selected backend, with an isolated database for each scenario."""
    from django.db import connection

    engine = engine or connection.vendor
    if engine == 'sqlite':
        with tempfile.TemporaryDirectory() as directory:
            yield {'DJANGO_DB_ENGINE': 'sqlite', 'DJANGO_DATA_DIR': directory}
        return
    if engine != 'postgresql':
        raise ValueError(f'Unsupported scenario database: {engine}')

    from psycopg import sql
    name = 'test_scenario_' + uuid.uuid4().hex
    configuration = connection.settings_dict
    with connection._nodb_cursor() as cursor:
        cursor.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    try:
        yield {
            'DJANGO_DB_ENGINE': 'postgresql', 'POSTGRES_DB': name,
            'POSTGRES_USER': configuration['USER'],
            'POSTGRES_PASSWORD': configuration['PASSWORD'],
            'POSTGRES_HOST': configuration['HOST'],
            'POSTGRES_PORT': str(configuration['PORT']),
        }
    finally:
        with connection._nodb_cursor() as cursor:
            cursor.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))


def database_rows():
    """Capture stored rows to detect writes during rejected migrations or preflight."""
    from django.db import connection

    snapshot = {}
    with connection.cursor() as cursor:
        for table in sorted(connection.introspection.table_names(cursor)):
            cursor.execute(f'SELECT * FROM {connection.ops.quote_name(table)}')
            snapshot[table] = sorted(cursor.fetchall(), key=repr)
    return snapshot


class CustomerAdminSetup:
    """An operator whose customer permissions come from their team group."""

    @classmethod
    def setUpTestData(cls):
        cls.team = Team.objects.create(name='Customer operations')
        cls.staff = create_account('operator@example.com', is_staff=True, team=cls.team)
        cls.customer = create_account('client@example.com')
        cls.other_staff = create_account('colleague@example.com', is_staff=True)
        cls.group = Group.objects.create(name='Customer editors')
        cls.team.groups.add(cls.group)

    def setUp(self):
        self.client.force_login(self.staff)

    def grant(self, *codes):
        self.group.permissions.set(Permission.objects.filter(
            content_type__app_label='accounts', codename__in=codes))


class TeamSetup:
    """Two teams with leads, ordinary members, and unassigned staff."""

    @classmethod
    def setUpTestData(cls):
        cls.support = Team.objects.create(name='Support')
        cls.sales = Team.objects.create(name='Sales')
        cls.admin = get_user_model().objects.create_superuser(
            'team-admin@example.com', PASSWORD, first_name='Sam', last_name='Lee',
        )
        cls.lead = create_account('lead@example.com', is_staff=True, team=cls.support, is_team_lead=True)
        cls.second_lead = create_account('second-lead@example.com', is_staff=True, team=cls.support, is_team_lead=True)
        cls.member = create_account('member@example.com', is_staff=True, team=cls.support)
        cls.outsider = create_account('outsider@example.com', is_staff=True, team=cls.sales)
        cls.available = create_account('available@example.com', is_staff=True)
        cls.customer = create_account('customer@example.com')
        cls.group = Group.objects.create(name='Team readers')
        cls.permission = Permission.objects.get(content_type__app_label='teams', codename='view_team')
        cls.group.permissions.add(cls.permission)


class BlockingSetup:
    """Accounts spanning the roles that constrain blocking authority."""

    @classmethod
    def setUpTestData(cls):
        cls.team = Team.objects.create(name='Blocking operators')
        cls.group = Group.objects.create(name='Blocking permissions')
        cls.team.groups.add(cls.group)
        cls.operator = create_account('operator@block.example', is_staff=True, team=cls.team)
        cls.lead = create_account('lead@block.example', is_staff=True, is_team_lead=True, team=cls.team)
        cls.root = create_account('root@block.example', is_staff=True, is_superuser=True)
        cls.customer = create_account('customer@block.example')
        cls.staff = create_account('staff@block.example', is_staff=True)
        other_team = Team.objects.create(name='Other team')
        cls.other_staff = create_account('other-staff@block.example', is_staff=True, team=other_team)
        cls.other_lead = create_account('other-lead@block.example', is_staff=True, is_team_lead=True, team=other_team)
        cls.other_root = create_account('other-root@block.example', is_staff=True, is_superuser=True)

    def grant(self, *codes):
        self.group.permissions.set(Permission.objects.filter(content_type__app_label='accounts', codename__in=codes))

    def url(self, target, operation, *, section):
        return reverse(f'admin:accounts_{section}_{operation}', args=[target.pk])


class MigrationScenarioSetup:
    """Run migrations in a disposable database and return a named JSON report."""

    def run_migration_scenario(self, code, environment='staging'):
        with temporary_database() as database:
            result = run_django(code, environment=environment,
                                variables={'DJANGO_SECRET_KEY': 'test-only-secret'}, database=database)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class AuditAdminSetup:
    """An authenticated administrator, two teams, and a member to administer."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser(
            'audit-admin@example.com', PASSWORD, first_name='Audit', last_name='Admin',
        )
        cls.team = Team.objects.create(name='Support')
        cls.other = Team.objects.create(name='Operations')
        cls.lead = create_account('audit-lead@example.com', is_staff=True,
                                  team=cls.team, is_team_lead=True)
        cls.member = create_account('audit-member@example.com', is_staff=True)
        cls.group = Group.objects.create(name='Readers')
        cls.second_group = Group.objects.create(name='Editors')

    def setUp(self):
        self.client.force_login(self.admin)

    def events(self):
        return list(LogEntry.objects.order_by('pk').values_list('action', flat=True))

    def save_team(self, **overrides):
        data = {'name': self.team.name, 'description': self.team.description,
                'is_active': 'on', 'groups': [], '_save': 'Save'}
        data.update(overrides)
        return self.client.post(reverse('admin:teams_team_change', args=[self.team.pk]), data)

    def save_staff_profile(self, **overrides):
        self.member.refresh_from_db()
        data = {'email': self.member.email, 'first_name': self.member.first_name,
                'last_name': self.member.last_name, 'is_staff': 'on',
                'is_active': 'on' if self.member.is_active else '',
                'is_team_lead': 'on' if self.member.is_team_lead else '',
                'team': self.member.team_id or '', '_save': 'Save'}
        data.update(overrides)
        return self.client.post(reverse('admin:accounts_user_change', args=[self.member.pk]), data)


@contextmanager
def authenticated_browser_page(live_server_url, session_cookie, *, viewport=None):
    """Open a real browser with the session established by Django's test client."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            context = browser.new_context(viewport=viewport)
            context.add_cookies([{
                'name': session_cookie.key,
                'value': session_cookie.value,
                'url': live_server_url,
            }])
            yield context.new_page()
        finally:
            browser.close()


def approve_seed_cutover():
    """Explicitly approve seeded team access in disposable staging fixtures."""
    from io import StringIO
    from django.core.management import call_command
    from django.core.management.base import CommandError
    from django.db import connection
    from django.db.migrations.loader import MigrationLoader

    if ('accounts', '0010_team_only_access') in MigrationLoader(connection).applied_migrations:
        return
    call_command('migrate', 'accounts', '0009', verbosity=0)
    call_command('migrate', 'teams', '0003', verbosity=0)
    output = StringIO()
    try:
        call_command('check_team_cutover', stdout=output)
    except CommandError:
        pass
    report = json.loads(output.getvalue())
    if report['affected_staff']:
        raise AssertionError('Seed fixture has unreviewed permission losses')
    os.environ['TEAM_CUTOVER_APPROVAL'] = report['approval_fingerprint']
