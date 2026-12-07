"""Team access cutover preserves data and rejects unsafe transitions."""
from django.test import SimpleTestCase

from tests.helpers import MigrationScenarioSetup


class TeamOnlyMigrationTests(MigrationScenarioSetup, SimpleTestCase):
    def test_production_rollout_removes_legacy_access_without_creating_teams(self):
        """Catches legacy grants remaining effective after team permissions are removed."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from teams.models import Team
call_command('migrate', 'accounts', '0006', verbosity=0)
call_command('migrate', 'teams', verbosity=0)
User = get_user_model()
team = Team.objects.create(name='Support')
group = Group.objects.create(name='Legacy readers')
ct, _ = ContentType.objects.get_or_create(app_label='teams', model='team')
permission, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'Can view team'})
group.permissions.add(permission)
team.groups.add(group)
for email, staff, active, assigned in [('member@example.com', True, True, team), ('unassigned@example.com', True, True, None), ('inactive@example.com', True, False, None), ('customer@example.com', False, True, None)]:
    user = User.objects.create(email=email, first_name='Alex', last_name='Rivera', is_staff=staff, is_active=active, team=team if staff else assigned)
    user.groups.add(group)
peer = User.objects.create(email='peer@example.com', first_name='Sam', last_name='Lee', is_staff=True)
call_command('migrate', verbosity=0)
team.groups.clear()
print(json.dumps({u.email: {
    'has_direct_grant': u.user_permissions.filter(pk=permission.pk).exists(),
    'can_view_team': u.has_perm('teams.view_team'),
} for u in User.objects.all()}))
''', environment='production')
        self.assertEqual(report, {
            'member@example.com': {
                'has_direct_grant': False,
                'can_view_team': False,
            },
            'unassigned@example.com': {
                'has_direct_grant': False,
                'can_view_team': False,
            },
            'inactive@example.com': {
                'has_direct_grant': False,
                'can_view_team': False,
            },
            'customer@example.com': {
                'has_direct_grant': False,
                'can_view_team': False,
            },
            'peer@example.com': {
                'has_direct_grant': False,
                'can_view_team': False,
            },
        })

    def test_unsafe_cutover_preserves_grants_memberships_and_migration_state(self):
        """Catches destructive writes before validation, automatic grant sharing, and membership rewrites."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, Group
from django.contrib.contenttypes.models import ContentType
from accounts.models import LegacyAccessSnapshot, TeamMembershipHistory
from teams.models import Team
call_command('migrate', 'accounts', '0009', verbosity=0)
call_command('migrate', 'teams', verbosity=0)
User = get_user_model()
team = Team.objects.create(name='Mixed grants')
disabled = Team.objects.create(name='Disabled', is_active=False)
ct, _ = ContentType.objects.get_or_create(app_label='teams', model='team')
view, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'View team'})
change, _ = Permission.objects.get_or_create(content_type=ct, codename='change_team', defaults={'name': 'Change team'})
group = Group.objects.create(name='Team readers')
group.permissions.add(view)
team.groups.add(group)
disabled.groups.add(group)
users = []
for email, assigned, active, lead, personal in [
    ('lead@example.com', team, True, True, True),
    ('peer@example.com', team, False, False, False),
    ('disabled@example.com', disabled, True, False, True),
    ('unassigned@example.com', None, True, False, True),
    ('customer@example.com', None, True, False, True),
]:
    u = User.objects.create(email=email, first_name='A', last_name='User',
        is_staff=email != 'customer@example.com', team=assigned, is_active=active, is_team_lead=lead)
    if personal:
        u.user_permissions.add(change)
        u.groups.add(group)
    users.append(u)
history_count = TeamMembershipHistory.objects.count()
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
before = list(connection.connection.iterdump())
try:
    call_command('migrate', verbosity=0)
except RuntimeError as error:
    message = str(error)
else:
    raise AssertionError('Unsafe cutover was accepted')
unchanged = before == list(connection.connection.iterdump())
print(json.dumps({
    'unchanged': unchanged,
    'applied': ('accounts', '0010_team_only_access') in MigrationRecorder(connection).applied_migrations(),
    'actionable': all((value in message for value in ['lead@example.com', 'disabled@example.com', 'unassigned@example.com', 'check_team_cutover --database default'])),
}))
''', environment='production')
        self.assertEqual(report, {
            'unchanged': True,
            'applied': False,
            'actionable': True,
        })
