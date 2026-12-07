"""First-run staging setup supplies a usable demo without overwriting existing data."""
from django.test import SimpleTestCase

from tests.helpers import MigrationScenarioSetup


class StagingSetupTests(MigrationScenarioSetup, SimpleTestCase):
    def test_fresh_setup_creates_seven_staff_and_five_thousand_customers(self):
        """Catches wrong totals, duplicate admins, unusable staff logins, and missing team access."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model, authenticate
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from teams.models import Team
call_command('setup_staging', verbosity=0)
User = get_user_model()
staff = User.objects.filter(is_staff=True)
customers = User.objects.filter(is_staff=False)
operator = User.objects.get(email='tyler.durden@fightclub.example')
client = Client()
logged_in = client.login(email='admin@example.com', password='admin')
print(json.dumps({
    'staff_count': staff.count(), 'customer_count': customers.count(),
    'superusers': list(staff.filter(is_superuser=True).values_list('email', flat=True)),
    'leads': list(staff.filter(is_team_lead=True).values_list('email', flat=True)),
    'staff_login': authenticate(username=operator.email, password='staging-demo').pk == operator.pk,
    'admin_login': logged_in, 'admin_status': client.get('/admin/', HTTP_HOST='localhost').status_code,
    'teams': list(Team.objects.values_list('name', flat=True)),
    'customer_bounds': [customers.order_by('email').first().email, customers.order_by('email').last().email],
    'invalid_customers': customers.filter(first_name='').count() + customers.filter(last_name='').count()
        + customers.filter(is_superuser=True).count() + customers.filter(team__isnull=False).count(),
    'customer_passwords': any(user.has_usable_password() for user in customers),
    'team_permissions': [operator.has_perm('accounts.view_customer'), operator.has_perm('accounts.change_customer')],
    'direct_groups': sum(user.groups.count() for user in staff),
    'pending_migrations': bool(MigrationExecutor(connection).migration_plan(MigrationExecutor(connection).loader.graph.leaf_nodes())),
}))
''')
        self.assertEqual(report, {
            'staff_count': 7, 'customer_count': 5000,
            'superusers': ['admin@example.com'],
            'leads': ['narrator@fightclub.example', 'tyler.durden@fightclub.example'],
            'staff_login': True, 'admin_login': True, 'admin_status': 200,
            'teams': ['Operations Team', 'Tech Support'],
            'customer_bounds': ['customer00001@staging.example', 'customer05000@staging.example'],
            'invalid_customers': 0, 'customer_passwords': False,
            'team_permissions': [True, True], 'direct_groups': 0,
            'pending_migrations': False,
        })

    def test_repeat_setup_preserves_edits_deletions_and_new_accounts(self):
        """Catches resets to passwords, permissions or team state, and recreation of deleted demo rows."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from teams.models import Team
from tests.helpers import database_rows
call_command('setup_staging', verbosity=0)
User = get_user_model()
admin = User.objects.get(email='admin@example.com')
admin.first_name = 'Edited'
admin.set_password('Changed-by-reviewer-719!')
admin.save()
team = Team.objects.get(name='Tech Support')
team.is_active = False
team.save()
team.groups.first().permissions.clear()
User.objects.get(email='customer00001@staging.example').delete()
User.objects.get(email='robert.paulson@fightclub.example').delete()
User.objects.create_user('added@example.com', 'Added-password-719!', first_name='New', last_name='Person')
before = database_rows()
call_command('setup_staging', verbosity=0)
admin.refresh_from_db()
print(json.dumps({'unchanged': before == database_rows(),
    'staff': User.objects.filter(is_staff=True).count(), 'customers': User.objects.filter(is_staff=False).count(),
    'edited_name': admin.first_name, 'edited_password': admin.check_password('Changed-by-reviewer-719!'),
    'deleted_customer_restored': User.objects.filter(email='customer00001@staging.example').exists(),
    'deleted_staff_restored': User.objects.filter(email='robert.paulson@fightclub.example').exists(),
    'added_account_preserved': User.objects.filter(email='added@example.com').exists()}))
''')
        self.assertEqual(report, {
            'unchanged': True, 'staff': 6, 'customers': 5000,
            'edited_name': 'Edited', 'edited_password': True,
            'deleted_customer_restored': False, 'deleted_staff_restored': False,
            'added_account_preserved': True,
        })

    def test_production_refuses_setup_without_creating_tables(self):
        """Catches accidentally installing demo schema or sample credentials in production."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
before = connection.introspection.table_names()
try:
    call_command('setup_staging', verbosity=0)
except CommandError as error:
    message = str(error)
else:
    raise AssertionError('Production accepted demo setup')
print(json.dumps({'unchanged': before == connection.introspection.table_names(), 'message': message}))
''', environment='production')
        self.assertTrue(report['unchanged'])
        self.assertIn('staging', report['message'])

    def test_existing_migrated_staging_is_left_unchanged(self):
        """Catches deleting an existing roster or adding demo customers to an imported database."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from tests.helpers import approve_seed_cutover, database_rows
approve_seed_cutover()
call_command('migrate', verbosity=0)
before = database_rows()
call_command('setup_staging', verbosity=0)
User = get_user_model()
print(json.dumps({'unchanged': before == database_rows(), 'staff': User.objects.filter(is_staff=True).count(),
                  'customers': User.objects.filter(is_staff=False).count()}))
''')
        self.assertEqual(report, {'unchanged': True, 'staff': 8, 'customers': 0})

    def test_existing_database_with_pending_migrations_requires_manual_rollout(self):
        """Catches automatically advancing an existing database through permission cutover."""
        report = self.run_migration_scenario('''
import json
from django.core.management import call_command
from django.core.management.base import CommandError
from tests.helpers import database_rows
call_command('migrate', 'accounts', '0002', verbosity=0)
before = database_rows()
try:
    call_command('setup_staging', verbosity=0)
except CommandError as error:
    message = str(error)
else:
    raise AssertionError('Existing migrations were automatically applied')
print(json.dumps({'unchanged': before == database_rows(), 'message': message}))
''')
        self.assertTrue(report['unchanged'])
        self.assertIn('migrate', report['message'])
