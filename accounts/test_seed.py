"""Provisional migration scenarios; the README contracts still need user confirmation."""
import json
from django.test import SimpleTestCase

from .testing import run_django, temporary_database


class StagingMigrationTests(SimpleTestCase):
    def run_migration_scenario(self, code, environment='staging'):
        with temporary_database() as database:
            result = run_django(code, environment=environment,
                                variables={'DJANGO_SECRET_KEY': 'test-only-secret'}, database=database)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_fresh_staging_contains_exactly_the_documented_roster_without_login_passwords(self):
        """Catches wrong identities, roles, teams, names, extra accounts, or usable default passwords."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from teams.models import Team
call_command('migrate', verbosity=0)
User = get_user_model()
print(json.dumps({
    'teams': list(Team.objects.order_by('name').values_list('name', flat=True)),
    'users': [[u.email, u.first_name, u.last_name, u.team.name if u.team else None,
               u.is_superuser, u.is_team_lead, u.is_staff, u.is_active, u.has_usable_password()]
              for u in User.objects.order_by('email')],
}))
''')
        self.assertEqual(report['teams'], ['Operations Team', 'Tech Support'])
        self.assertEqual(report['users'], [
            ['angel.face@fightclub.example', 'Angel', 'Face', 'Tech Support', False, False, True, True, False],
            ['lou@fightclub.example', 'Raymond', 'Hessel', 'Operations Team', False, False, True, True, False],
            ['marla.singer@fightclub.example', 'Marla', 'Singer', None, True, False, True, True, False],
            ['narrator@fightclub.example', 'Edward', 'Norton', 'Operations Team', False, True, True, True, False],
            ['richard.chesler@fightclub.example', 'Richard', 'Chesler', 'Operations Team', False, False, True, True, False],
            ['robert.paulson@fightclub.example', 'Robert', 'Paulson', 'Tech Support', False, False, True, True, False],
            ['tyler.durden@fightclub.example', 'Tyler', 'Durden', 'Tech Support', False, True, True, True, False],
        ])


    def test_seed_groups_grant_team_permissions_without_direct_user_assignment(self):
        """Catches missing group links, missing grants, or seeding direct user groups."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from teams.models import Team
call_command('migrate', verbosity=0)
print(json.dumps({
    'groups': list(Group.objects.order_by('name').values_list('name', flat=True)),
    'grants': {g.name: sorted(g.permissions.values_list('content_type__app_label', 'codename')) for g in Group.objects.all()},
    'teams': [[t.name, list(t.groups.values_list('name', flat=True))]
              for t in Team.objects.order_by('name')],
    'staff': [[u.email, u.has_perm('teams.view_team'), u.has_perm('teams.change_team'), u.groups.count()]
              for u in get_user_model().objects.filter(is_superuser=False).order_by('email')],
}))
''')
        self.assertEqual(report['groups'], ['Operations Coordinators', 'Tech Support Agents'])
        self.assertEqual(report['teams'], [
            ['Operations Team', ['Operations Coordinators']],
            ['Tech Support', ['Tech Support Agents']],
        ])
        self.assertEqual(report['grants'], {
            'Tech Support Agents': [['accounts', 'view_user'], ['teams', 'view_team']],
            'Operations Coordinators': [
                ['accounts', 'view_user'], ['admin', 'view_logentry'], ['teams', 'view_team'],
            ],
        })
        self.assertEqual(len(report['staff']), 6)
        for email, can_view, can_change, direct_groups in report['staff']:
            with self.subTest(email=email):
                self.assertEqual([can_view, can_change, direct_groups], [True, False, 0])

    def test_seed_preserves_matching_existing_account_and_team(self):
        """Catches case-sensitive duplicate seeding or overwriting an existing password and profile."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.contrib.auth import get_user_model
from teams.models import Team
call_command('migrate', 'accounts', '0002', verbosity=0)
# Historical models are needed only to arrange a database from before the name migration.
state = MigrationExecutor(connection).loader.project_state([('accounts', '0002_initial')]).apps
OldUser = state.get_model('accounts', 'User')
OldTeam = state.get_model('teams', 'Team')
team = OldTeam.objects.create(name='Team A')
old = OldUser.objects.create(email='TYLER.DURDEN@fightclub.example', name='Existing Person',
                             password='!keep-this-password', is_staff=True, team=team, is_active=False)
old_id, team_id = old.pk, team.pk
call_command('migrate', verbosity=0)
user = get_user_model().objects.get(pk=old_id)
print(json.dumps({
    'matching_users': get_user_model().objects.filter(email__iexact='tyler.durden@fightclub.example').count(),
    'team_preserved': Team.objects.get(name='Tech Support').pk == team_id,
    'name': user.get_full_name(), 'password': user.password,
    'active': user.is_active, 'lead': user.is_team_lead, 'team_preserved_on_user': user.team_id == team_id,
}))
''')
        self.assertEqual(report, {
            'matching_users': 1, 'team_preserved': True, 'name': 'Existing Person',
            'password': '!keep-this-password', 'active': False, 'lead': False,
            'team_preserved_on_user': True,
        })

    def test_role_reassignment_preserves_existing_credentials_and_other_account_details(self):
        """Catches fixing seeded roles by deleting accounts or resetting their credentials/status."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.contrib.auth import get_user_model
call_command('migrate', 'accounts', '0003', verbosity=0)
state = MigrationExecutor(connection).loader.project_state([('accounts', '0003_seed_teams_and_users')]).apps
OldUser = state.get_model('accounts', 'User')
ids = {}
for email in ('narrator@fightclub.example', 'marla.singer@fightclub.example'):
    user = OldUser.objects.get(email=email)
    ids[email] = user.pk
    OldUser.objects.filter(pk=user.pk).update(password='!preserve-edited-password', is_active=False)
call_command('migrate', verbosity=0)
print(json.dumps([[u.email, u.pk == ids[u.email], u.password, u.is_active, u.is_superuser,
                   u.is_team_lead, u.team.name if u.team else None]
                  for u in get_user_model().objects.filter(email__in=ids).order_by('email')]))
''')
        self.assertEqual(report, [
            ['marla.singer@fightclub.example', True, '!preserve-edited-password', False, True, False, None],
            ['narrator@fightclub.example', True, '!preserve-edited-password', False, False, True, 'Operations Team'],
        ])

    def test_legacy_names_are_split_without_changing_logins_or_passwords(self):
        """Catches dropping legacy surnames, blank required names, or rewriting login credentials."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.contrib.auth import get_user_model
call_command('migrate', 'accounts', '0004', verbosity=0)
state = MigrationExecutor(connection).loader.project_state([('accounts', '0004_narrator_leads_team_b')]).apps
OldUser = state.get_model('accounts', 'User')
for email, name in [('multi@example.com', 'Alex Rivera Chen'), ('single@example.com', 'Prince')]:
    OldUser.objects.create(email=email, name=name, password='!legacy-password')
call_command('migrate', verbosity=0)
print(json.dumps(list(get_user_model().objects.order_by('email').values_list(
    'email', 'first_name', 'last_name', 'password'))))
''', environment='production')
        self.assertEqual(report, [
            ['multi@example.com', 'Alex', 'Rivera Chen', '!legacy-password'],
            ['single@example.com', 'Prince', 'Unknown', '!legacy-password'],
        ])

    def test_repeated_migrate_does_not_reset_edited_staging_accounts(self):
        """Catches seeding on every migrate and undoing real administrator edits."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
call_command('migrate', verbosity=0)
User = get_user_model()
user = User.objects.get(email='lou@fightclub.example')
user.first_name = 'Edited'
user.set_password('Explicitly-chosen-password-719!')
user.save()
call_command('migrate', verbosity=0)
user.refresh_from_db()
print(json.dumps([User.objects.count(), user.first_name,
                  user.check_password('Explicitly-chosen-password-719!')]))
''')
        self.assertEqual(report, [7, 'Edited', True])

    def test_reversing_seed_and_role_migrations_keeps_existing_accounts_and_teams(self):
        """Catches seed rollback deleting identities that may already have been used."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
call_command('migrate', 'accounts', '0004', verbosity=0)
call_command('migrate', 'accounts', '0002', verbosity=0)
state = MigrationExecutor(connection).loader.project_state([('accounts', '0002_initial')]).apps
print(json.dumps([state.get_model('accounts', 'User').objects.count(),
                  state.get_model('teams', 'Team').objects.count()]))
''')
        self.assertEqual(report, [7, 2])


class AccessPreservationMigrationTests(SimpleTestCase):
    run_migration_scenario = StagingMigrationTests.run_migration_scenario
    def test_production_rollout_preserves_legacy_staff_access_without_sharing_it(self):
        """Catches skipped production conversion, lost overlaps, and grants leaking to teammates."""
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
    user = User.objects.create(email=email, first_name='Alex', last_name='Rivera', is_staff=staff, is_active=active, team=assigned)
    user.groups.add(group)
peer = User.objects.create(email='peer@example.com', first_name='Sam', last_name='Lee', is_staff=True)
call_command('migrate', verbosity=0)
team.groups.clear()
print(json.dumps({u.email: [u.user_permissions.filter(pk=permission.pk).exists(), u.has_perm('teams.view_team')] for u in User.objects.all()}))
''', environment='production')
        self.assertEqual(report, {
            'member@example.com': [False, False], 'unassigned@example.com': [False, True],
            'inactive@example.com': [False, False], 'customer@example.com': [False, False],
            'peer@example.com': [False, False],
        })

    def test_conflicting_team_grants_abort_without_partial_conversion(self):
        """Catches shared-team privilege escalation and partially committed cutovers."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from teams.models import Team
call_command('migrate', 'accounts', '0009', verbosity=0)
call_command('migrate', 'teams', verbosity=0)
User = get_user_model()
team = Team.objects.create(name='Mixed legacy grants')
ct, _ = ContentType.objects.get_or_create(app_label='teams', model='team')
p, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'View team'})
a = User.objects.create(email='a@example.com', first_name='A', last_name='User', is_staff=True, team=team)
b = User.objects.create(email='b@example.com', first_name='B', last_name='User', is_staff=True, team=team, is_active=False)
a.user_permissions.add(p)
try:
    call_command('migrate', verbosity=0)
except RuntimeError as error:
    print(json.dumps(['different legacy permission sets' in str(error), a.user_permissions.count(), team.groups.count(), User.objects.get(pk=b.pk).team_id == team.pk]))
else:
    print(json.dumps(['unexpected success']))
''', environment='production')
        self.assertEqual(report, [True, 1, 0, True])

    def test_rollout_moves_unassigned_grants_into_revocable_team_and_keeps_snapshot(self):
        """Catches losing personal grants, grouping unlike grants, and leaving hidden grants live."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from accounts.models import LegacyAccessSnapshot
from teams.models import Team
call_command('migrate', 'accounts', '0009', verbosity=0)
call_command('migrate', 'teams', verbosity=0)
User = get_user_model()
ct, _ = ContentType.objects.get_or_create(app_label='teams', model='team')
p, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'View team'})
for email, active in [('a@example.com', True), ('b@example.com', False)]:
    u = User.objects.create(email=email, first_name='A', last_name='User', is_staff=True, is_active=active)
    u.user_permissions.add(p)
call_command('migrate', verbosity=0)
a, b = [User.objects.get(email=email) for email in ('a@example.com', 'b@example.com')]
before = [a.has_perm('teams.view_team'), b.has_perm('teams.view_team'), a.team_id == b.team_id, a.user_permissions.count(), LegacyAccessSnapshot.objects.get(user_id=a.pk).grants['personal_permission_ids'] == [p.pk]]
Team.objects.filter(pk=a.team_id).update(is_active=False)
print(json.dumps(before + [a.has_perm('teams.view_team')]))
''', environment='production')
        self.assertEqual(report, [True, False, True, 0, True, False])

    def test_existing_team_gets_only_shared_missing_grants(self):
        """Catches losing shared extras or moving leads during cutover."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, Group
from django.contrib.contenttypes.models import ContentType
from teams.models import Team
call_command('migrate', 'accounts', '0009', verbosity=0)
call_command('migrate', 'teams', verbosity=0)
User = get_user_model()
team = Team.objects.create(name='Existing support')
ct, _ = ContentType.objects.get_or_create(app_label='teams', model='team')
p, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'View team'})
for email, lead in [('lead@example.com', True), ('member@example.com', False)]:
    u = User.objects.create(email=email, first_name='A', last_name='User', is_staff=True, team=team, is_team_lead=lead)
    u.user_permissions.add(p)
call_command('migrate', verbosity=0)
lead = User.objects.get(email='lead@example.com')
print(json.dumps([lead.team_id == team.pk, lead.is_team_lead, lead.has_perm('teams.view_team'), User.objects.filter(user_permissions=p).count()]))
''', environment='production')
        self.assertEqual(report, [True, True, True, 0])

    def test_inactive_team_with_legacy_grants_blocks_cutover(self):
        """Catches silently revoking personal grants or reactivating a disabled team."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from teams.models import Team
call_command('migrate', 'accounts', '0009', verbosity=0)
call_command('migrate', 'teams', verbosity=0)
team = Team.objects.create(name='Disabled', is_active=False)
u = get_user_model().objects.create(email='a@example.com', first_name='A', last_name='User', is_staff=True, team=team)
ct, _ = ContentType.objects.get_or_create(app_label='teams', model='team')
p, _ = Permission.objects.get_or_create(content_type=ct, codename='view_team', defaults={'name': 'View team'})
u.user_permissions.add(p)
try:
    call_command('migrate', verbosity=0)
except RuntimeError as error:
    print(json.dumps(['inactive team' in str(error), Team.objects.get(pk=team.pk).is_active, u.user_permissions.count()]))
else:
    print(json.dumps(['unexpected success']))
''', environment='production')
        self.assertEqual(report, [True, False, 1])
