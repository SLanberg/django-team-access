import json

from django.test import SimpleTestCase

from tests.helpers import run_django, temporary_database


class CutoverCheckTests(SimpleTestCase):
    def test_preflight_reports_losses_without_writing_and_passes_after_reconciliation(self):
        """Catches omitted group grants, unsafe teams, false superuser alarms, and writes."""
        code = '''
import json
from io import StringIO
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.loader import MigrationLoader
call_command('migrate', 'accounts', '0009', verbosity=0)
call_command('migrate', 'teams', '0003', verbosity=0)
loader = MigrationLoader(connection)
apps = loader.project_state(list(loader.applied_migrations)).apps
User = apps.get_model('accounts', 'User')
Team = apps.get_model('teams', 'Team')
Group = apps.get_model('auth', 'Group')
Permission = apps.get_model('auth', 'Permission')
ContentType = apps.get_model('contenttypes', 'ContentType')
ct, _ = ContentType.objects.get_or_create(app_label='teams', model='team')
view, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'View team'})
change, _ = Permission.objects.get_or_create(content_type=ct, codename='change_team', defaults={'name': 'Change team'})
readers = Group.objects.create(name='Readers')
readers.permissions.add(view)
editors = Group.objects.create(name='Editors')
editors.permissions.add(change)
team = Team.objects.create(name='Support')
team.groups.add(readers)
disabled = Team.objects.create(name='Disabled', is_active=False)
disabled.groups.add(readers)
users = []
for email, assigned, active, superuser in [
    ('covered@example.com', team, True, False),
    ('personal@example.com', team, True, False),
    ('group@example.com', team, True, False),
    ('unassigned@example.com', None, True, False),
    ('disabled@example.com', disabled, True, False),
    ('inactive@example.com', None, False, False),
    ('admin@example.com', None, True, True),
]:
    user = User.objects.create(email=email, first_name='A', last_name='User',
        is_staff=True, is_active=active, is_superuser=superuser, team=assigned)
    user.groups.add(editors if email == 'group@example.com' else readers)
    if email == 'personal@example.com':
        user.user_permissions.add(change)
    users.append(user)
customer = User.objects.create(email='customer@example.com', first_name='A', last_name='User', is_staff=False)
customer.user_permissions.add(change)
before = list(connection.connection.iterdump())
output = StringIO()
try:
    call_command('check_team_cutover', stdout=output)
    status = 0
except CommandError as error:
    status = error.returncode
unchanged = before == list(connection.connection.iterdump())
report = json.loads(output.getvalue())
team.groups.add(editors)
for user in users:
    if not user.is_superuser:
        user.team = team
        user.save()
success = StringIO()
call_command('check_team_cutover', stdout=success)
call_command('migrate', verbosity=0)
try:
    call_command('check_team_cutover', stdout=StringIO())
    refused = False
except CommandError as error:
    refused = 'already applied' in str(error)
print(json.dumps({'status': status, 'unchanged': unchanged, 'report': report,
    'success': json.loads(success.getvalue()), 'refused_after_cutover': refused}))
'''
        with temporary_database() as database:
            result = run_django(code, environment='production',
                                variables={'DJANGO_SECRET_KEY': 'test-only-secret'}, database=database)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = json.loads(result.stdout)
        self.assertEqual(result['status'], 1)
        self.assertTrue(result['unchanged'])
        self.assertFalse(result['report']['safe_to_clear_legacy_grants'])
        affected = result['report']['affected_staff']
        self.assertEqual({row['email']: row['missing_permissions'] for row in affected}, {
            'personal@example.com': ['teams.change_team'],
            'group@example.com': ['teams.change_team'],
            'unassigned@example.com': ['teams.view_team'],
            'disabled@example.com': ['teams.view_team'],
            'inactive@example.com': ['teams.view_team'],
        })
        disabled = next(row for row in affected if row['email'] == 'disabled@example.com')
        self.assertEqual([disabled['team_name'], disabled['team_active']], ['Disabled', False])
        self.assertEqual(result['success'], {
            'staff_checked': 7, 'affected_staff': [], 'safe_to_clear_legacy_grants': True,
        })
        self.assertTrue(result['refused_after_cutover'])
