import json

from django.test import SimpleTestCase

from tests.helpers import run_django, temporary_database


class CutoverCheckTests(SimpleTestCase):
    def test_preflight_reports_losses_without_writing_and_passes_after_reconciliation(self):
        """Catches omitted grants, unapproved gains, overriding losses, stale approvals, and destructive failed cutovers."""
        code = '''
import json
import os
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
# Even the exact fingerprint must never authorize permission losses.
os.environ['TEAM_CUTOVER_APPROVAL'] = report['approval_fingerprint']
try:
    call_command('migrate', verbosity=0)
    losses_not_approvable = False
except RuntimeError as error:
    losses_not_approvable = 'legacy permissions would be lost' in str(error) and before == list(connection.connection.iterdump())
team.groups.add(editors)
for user in users:
    if not user.is_superuser:
        user.team = team
        user.save()
success = StringIO()
try:
    call_command('check_team_cutover', stdout=success)
except CommandError:
    pass
review = json.loads(success.getvalue())
before_approval = list(connection.connection.iterdump())
try:
    call_command('migrate', verbosity=0)
    unapproved_blocked = False
except RuntimeError as error:
    unapproved_blocked = 'permission increases' in str(error) and before_approval == list(connection.connection.iterdump())
os.environ['TEAM_CUTOVER_APPROVAL'] = 'incorrect-fingerprint'
try:
    call_command('check_team_cutover', stdout=StringIO())
    wrong_approval_blocked = False
except CommandError:
    wrong_approval_blocked = True
os.environ['TEAM_CUTOVER_APPROVAL'] = review['approval_fingerprint']
call_command('check_team_cutover', stdout=StringIO())
# A successful manual check must not authorize later, changed database state.
team.groups.remove(editors)
before_cutover = list(connection.connection.iterdump())
try:
    call_command('migrate', verbosity=0)
    blocked_after_change = False
except RuntimeError:
    blocked_after_change = before_cutover == list(connection.connection.iterdump())
team.groups.add(editors)
# Membership changes invalidate approval even when gains stay the same.
users[0].is_team_lead = True
users[0].save()
try:
    call_command('migrate', verbosity=0)
    stale_approval_blocked = False
except RuntimeError as error:
    stale_approval_blocked = 'permission increases' in str(error)
updated = StringIO()
try:
    call_command('check_team_cutover', stdout=updated)
except CommandError:
    pass
os.environ['TEAM_CUTOVER_APPROVAL'] = json.loads(updated.getvalue())['approval_fingerprint']
call_command('migrate', verbosity=0)
cleared = all(not user.groups.exists() and not user.user_permissions.exists() for user in users)
customer_preserved = customer.user_permissions.filter(pk=change.pk).exists()
try:
    call_command('check_team_cutover', stdout=StringIO())
    refused = False
except CommandError as error:
    refused = 'already applied' in str(error)
print(json.dumps({'status': status, 'unchanged': unchanged, 'report': report,
    'success': json.loads(success.getvalue()), 'refused_after_cutover': refused,
    'blocked_after_change': blocked_after_change, 'cleared': cleared,
    'customer_preserved': customer_preserved, 'losses_not_approvable': losses_not_approvable, 'unapproved_blocked': unapproved_blocked,
    'wrong_approval_blocked': wrong_approval_blocked, 'stale_approval_blocked': stale_approval_blocked}))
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
        self.assertEqual(result['success']['affected_staff'], [])
        self.assertTrue(result['success']['safe_to_clear_legacy_grants'])
        self.assertEqual({row['email']: row['gained_permissions'] for row in result['success']['permission_increases']}, {
            'covered@example.com': ['teams.change_team'],
            'group@example.com': ['teams.view_team'],
            'unassigned@example.com': ['teams.change_team'],
            'disabled@example.com': ['teams.change_team'],
            'inactive@example.com': ['teams.change_team'],
        })
        self.assertFalse(result['success']['ready_for_cutover'])
        self.assertFalse(result['success']['increases_approved'])
        self.assertTrue(result['losses_not_approvable'])
        self.assertTrue(result['unapproved_blocked'])
        self.assertTrue(result['wrong_approval_blocked'])
        self.assertTrue(result['stale_approval_blocked'])
        self.assertTrue(result['refused_after_cutover'])
        self.assertTrue(result['blocked_after_change'])
        self.assertTrue(result['cleared'])
        self.assertTrue(result['customer_preserved'])

    def test_staff_without_legacy_grants_need_approval_for_new_team_access(self):
        """Catches skipping grantless or inactive staff, and requiring approval for exempt accounts."""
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
permission, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'View team'})
group = Group.objects.create(name='Readers')
group.permissions.add(permission)
team = Team.objects.create(name='Enabled')
team.groups.add(group)
disabled = Team.objects.create(name='Disabled', is_active=False)
disabled.groups.add(group)
for email, staff, active, superuser, assigned in [
    ('new@example.com', True, True, False, team),
    ('inactive@example.com', True, False, False, team),
    ('super@example.com', True, True, True, team),
    ('customer@example.com', False, True, False, None),
    ('disabled@example.com', True, True, False, disabled),
]:
    User.objects.create(email=email, first_name='A', last_name='User',
        is_staff=staff, is_active=active, is_superuser=superuser, team=assigned)
before = list(connection.connection.iterdump())
output = StringIO()
try:
    call_command('check_team_cutover', stdout=output)
    status = 0
except CommandError as error:
    status = error.returncode
try:
    call_command('migrate', verbosity=0)
    blocked = False
except RuntimeError as error:
    blocked = 'permission increases' in str(error)
print(json.dumps({'report': json.loads(output.getvalue()), 'status': status,
    'blocked': blocked, 'unchanged': before == list(connection.connection.iterdump())}))
'''
        with temporary_database() as database:
            result = run_django(code, environment='production',
                                variables={'DJANGO_SECRET_KEY': 'test-only-secret'}, database=database)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = json.loads(result.stdout)
        self.assertEqual(result['status'], 1)
        self.assertTrue(result['blocked'])
        self.assertTrue(result['unchanged'])
        self.assertEqual(result['report']['affected_staff'], [])
        self.assertFalse(result['report']['ready_for_cutover'])
        self.assertEqual({row['email']: row['gained_permissions']
                          for row in result['report']['permission_increases']}, {
            'new@example.com': ['teams.view_team'],
            'inactive@example.com': ['teams.view_team'],
        })
