"""Historical account migrations preserve identities, names, credentials, and data."""
from django.test import SimpleTestCase

from tests.helpers import MigrationScenarioSetup


class IdentityMigrationTests(MigrationScenarioSetup, SimpleTestCase):
    def test_seed_preserves_matching_existing_account_and_team(self):
        """Catches case-sensitive duplicate seeding or overwriting an existing password and profile."""
        report = self.run_migration_scenario('''
from tests.helpers import approve_seed_cutover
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
approve_seed_cutover()
call_command('migrate', verbosity=0)
user = get_user_model().objects.get(pk=old_id)
print(json.dumps({
    'matching_users': get_user_model().objects.filter(email__iexact='tyler.durden@fightclub.example').count(),
    'team_preserved': Team.objects.get(name='Tech Support').pk == team_id,
    'name': user.get_full_name(),
    'password': user.password,
    'active': user.is_active,
    'lead': user.is_team_lead,
    'team_preserved_on_user': user.team_id == team_id,
}))
''')
        self.assertEqual(report, {
            'matching_users': 1,
            'team_preserved': True,
            'name': 'Existing Person',
            'password': '!keep-this-password',
            'active': False,
            'lead': False,
            'team_preserved_on_user': True,
        })

    def test_role_reassignment_preserves_existing_credentials_and_other_account_details(self):
        """Catches fixing seeded roles by deleting accounts or resetting their credentials/status."""
        report = self.run_migration_scenario('''
from tests.helpers import approve_seed_cutover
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
approve_seed_cutover()
call_command('migrate', verbosity=0)
print(json.dumps([
    {
        'email': u.email,
        'identity_preserved': u.pk == ids[u.email],
        'password': u.password,
        'is_active': u.is_active,
        'is_superuser': u.is_superuser,
        'is_team_lead': u.is_team_lead,
        'team': u.team.name if u.team else None,
    }
    for u in get_user_model().objects.filter(email__in=ids).order_by('email')
]))
''')
        self.assertEqual(report, [
            {
                'email': 'marla.singer@fightclub.example',
                'identity_preserved': True,
                'password': '!preserve-edited-password',
                'is_active': False,
                'is_superuser': True,
                'is_team_lead': False,
                'team': None,
            },
            {
                'email': 'narrator@fightclub.example',
                'identity_preserved': True,
                'password': '!preserve-edited-password',
                'is_active': False,
                'is_superuser': False,
                'is_team_lead': True,
                'team': 'Operations Team',
            },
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
print(json.dumps(list(get_user_model().objects.order_by('email').values('email', 'first_name', 'last_name', 'password'))))
''', environment='production')
        self.assertEqual(report, [
            {
                'email': 'multi@example.com',
                'first_name': 'Alex',
                'last_name': 'Rivera Chen',
                'password': '!legacy-password',
            },
            {
                'email': 'single@example.com',
                'first_name': 'Prince',
                'last_name': 'Unknown',
                'password': '!legacy-password',
            },
        ])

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
print(json.dumps({
    'account_count': state.get_model('accounts', 'User').objects.count(),
    'team_count': state.get_model('teams', 'Team').objects.count(),
}))
''')
        self.assertEqual(report, {
            'account_count': 7,
            'team_count': 2,
        })
