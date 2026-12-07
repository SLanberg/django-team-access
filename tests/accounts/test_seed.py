"""Staging seeds install the documented roster and preserve administrator edits."""
from django.test import SimpleTestCase

from tests.helpers import MigrationScenarioSetup


class StagingMigrationTests(MigrationScenarioSetup, SimpleTestCase):
    def test_fresh_staging_contains_documented_roster_and_login_admin(self):
        """Catches wrong identities, roles, teams, names, extra accounts, or usable passwords on the original roster."""
        report = self.run_migration_scenario('''
from tests.helpers import approve_seed_cutover
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from teams.models import Team
approve_seed_cutover()
call_command('migrate', verbosity=0)
User = get_user_model()
print(json.dumps({
    'teams': list(Team.objects.order_by('name').values_list('name', flat=True)),
    'users': [
        {
            'email': u.email,
            'first_name': u.first_name,
            'last_name': u.last_name,
            'team': u.team.name if u.team else None,
            'is_superuser': u.is_superuser,
            'is_team_lead': u.is_team_lead,
            'is_staff': u.is_staff,
            'is_active': u.is_active,
            'has_password': u.has_usable_password(),
        }
        for u in User.objects.order_by('email')
    ],
}))
''')
        self.assertEqual(report['teams'], ['Operations Team', 'Tech Support'])
        self.assertEqual(report['users'], [
            {
                'email': 'admin@example.com',
                'first_name': 'Staging',
                'last_name': 'Admin',
                'team': None,
                'is_superuser': True,
                'is_team_lead': False,
                'is_staff': True,
                'is_active': True,
                'has_password': True,
            },
            {
                'email': 'angel.face@fightclub.example',
                'first_name': 'Angel',
                'last_name': 'Face',
                'team': 'Tech Support',
                'is_superuser': False,
                'is_team_lead': False,
                'is_staff': True,
                'is_active': True,
                'has_password': False,
            },
            {
                'email': 'lou@fightclub.example',
                'first_name': 'Raymond',
                'last_name': 'Hessel',
                'team': 'Operations Team',
                'is_superuser': False,
                'is_team_lead': False,
                'is_staff': True,
                'is_active': True,
                'has_password': False,
            },
            {
                'email': 'marla.singer@fightclub.example',
                'first_name': 'Marla',
                'last_name': 'Singer',
                'team': None,
                'is_superuser': True,
                'is_team_lead': False,
                'is_staff': True,
                'is_active': True,
                'has_password': False,
            },
            {
                'email': 'narrator@fightclub.example',
                'first_name': 'Edward',
                'last_name': 'Norton',
                'team': 'Operations Team',
                'is_superuser': False,
                'is_team_lead': True,
                'is_staff': True,
                'is_active': True,
                'has_password': False,
            },
            {
                'email': 'richard.chesler@fightclub.example',
                'first_name': 'Richard',
                'last_name': 'Chesler',
                'team': 'Operations Team',
                'is_superuser': False,
                'is_team_lead': False,
                'is_staff': True,
                'is_active': True,
                'has_password': False,
            },
            {
                'email': 'robert.paulson@fightclub.example',
                'first_name': 'Robert',
                'last_name': 'Paulson',
                'team': 'Tech Support',
                'is_superuser': False,
                'is_team_lead': False,
                'is_staff': True,
                'is_active': True,
                'has_password': False,
            },
            {
                'email': 'tyler.durden@fightclub.example',
                'first_name': 'Tyler',
                'last_name': 'Durden',
                'team': 'Tech Support',
                'is_superuser': False,
                'is_team_lead': True,
                'is_staff': True,
                'is_active': True,
                'has_password': False,
            },
        ])

    def test_staging_admin_can_log_in_and_password_changes_survive_migrate(self):
        """Catches wrong seed credentials, missing admin access, and password resets on relaunch."""
        report = self.run_migration_scenario('''
from tests.helpers import approve_seed_cutover
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.test import Client
approve_seed_cutover()
call_command('migrate', verbosity=0)
client = Client()
logged_in = client.login(email='admin@example.com', password='admin')
response = client.get('/admin/', HTTP_HOST='localhost')
user = get_user_model().objects.get(email='admin@example.com')
user.set_password('Changed-by-admin-719!')
user.save()
approve_seed_cutover()
call_command('migrate', verbosity=0)
user.refresh_from_db()
print(json.dumps({
    'login_succeeded': logged_in,
    'admin_status': response.status_code,
    'is_superuser': user.is_superuser,
    'changed_password_works': user.check_password('Changed-by-admin-719!'),
    'seed_password_works': user.check_password('admin'),
}))
''')
        self.assertEqual(report, {
            'login_succeeded': True,
            'admin_status': 200,
            'is_superuser': True,
            'changed_password_works': True,
            'seed_password_works': False,
        })

    def test_admin_seed_preserves_existing_matching_account(self):
        """Catches replacing credentials or duplicating an existing case-insensitive email."""
        report = self.run_migration_scenario('''
from tests.helpers import approve_seed_cutover
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
approve_seed_cutover()
call_command('migrate', 'accounts', '0014', verbosity=0)
User = get_user_model()
user = User.objects.create_user(email='ADMIN@example.com', password='Existing-password-719!',
                               first_name='Existing', last_name='Person', is_active=False)
approve_seed_cutover()
call_command('migrate', verbosity=0)
user.refresh_from_db()
print(json.dumps({
    'matching_accounts': User.objects.filter(email__iexact='admin@example.com').count(),
    'original_password_works': user.check_password('Existing-password-719!'),
    'first_name': user.first_name,
    'is_active': user.is_active,
    'is_superuser': user.is_superuser,
}))
''')
        self.assertEqual(report, {
            'matching_accounts': 1,
            'original_password_works': True,
            'first_name': 'Existing',
            'is_active': False,
            'is_superuser': False,
        })

    def test_seed_groups_grant_team_permissions_without_direct_user_assignment(self):
        """Catches missing group links, missing grants, or seeding direct user groups."""
        report = self.run_migration_scenario('''
from tests.helpers import approve_seed_cutover
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from teams.models import Team
approve_seed_cutover()
call_command('migrate', verbosity=0)
print(json.dumps({
    'groups': list(Group.objects.order_by('name').values_list('name', flat=True)),
    'grants': {g.name: sorted(g.permissions.values_list('content_type__app_label', 'codename')) for g in Group.objects.all()},
    'teams': [[t.name, list(t.groups.values_list('name', flat=True))] for t in Team.objects.order_by('name')],
    'staff': [
        {
            'email': u.email,
            'can_view_team': u.has_perm('teams.view_team'),
            'can_change_team': u.has_perm('teams.change_team'),
            'direct_group_count': u.groups.count(),
        }
        for u in get_user_model().objects.filter(is_superuser=False).order_by('email')
    ],
}))
''')
        self.assertEqual(report['groups'], ['Operations Coordinators', 'Tech Support Agents'])
        self.assertEqual(report['teams'], [
            ['Operations Team', ['Operations Coordinators']],
            ['Tech Support', ['Tech Support Agents']],
        ])
        self.assertEqual(report['grants'], {
            'Tech Support Agents': [
                ['accounts', 'view_user'],
                ['teams', 'view_team'],
            ],
            'Operations Coordinators': [
                ['accounts', 'view_user'],
                ['admin', 'view_logentry'],
                ['teams', 'view_team'],
            ],
        })
        self.assertEqual(len(report['staff']), 6)
        for staff in report['staff']:
            with self.subTest(email=staff['email']):
                self.assertTrue(staff['can_view_team'])
                self.assertFalse(staff['can_change_team'])
                self.assertEqual(staff['direct_group_count'], 0)

    def test_repeated_migrate_does_not_reset_edited_staging_accounts(self):
        """Catches seeding on every migrate and undoing real administrator edits."""
        report = self.run_migration_scenario('''
from tests.helpers import approve_seed_cutover
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
approve_seed_cutover()
call_command('migrate', verbosity=0)
User = get_user_model()
user = User.objects.get(email='lou@fightclub.example')
user.first_name = 'Edited'
user.set_password('Explicitly-chosen-password-719!')
user.save()
approve_seed_cutover()
call_command('migrate', verbosity=0)
user.refresh_from_db()
print(json.dumps({
    'account_count': User.objects.count(),
    'first_name': user.first_name,
    'chosen_password_works': user.check_password('Explicitly-chosen-password-719!'),
}))
''')
        self.assertEqual(report, {
            'account_count': 8,
            'first_name': 'Edited',
            'chosen_password_works': True,
        })
