"""Provisional startup scenarios; the README contracts still need user confirmation."""
import json
from django.test import SimpleTestCase

from tests.helpers import run_django, temporary_database

SETTINGS_REPORT = '''
import json
from django.conf import settings
print(json.dumps({
    'database': str(settings.DATABASES['default']['NAME']),
    'engine': settings.DATABASES['default']['ENGINE'],
    'debug': settings.DEBUG,
    'hosts': settings.ALLOWED_HOSTS,
    'secret': settings.SECRET_KEY,
}))
'''


class EnvironmentStartupTests(SimpleTestCase):
    def test_default_startup_uses_staging_database_and_local_hosts(self):
        """Catches accidental production selection or loss of local development defaults."""
        result = run_django(SETTINGS_REPORT, environment=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['database'], 'slanberg_staging')
        self.assertEqual(report['engine'], 'django.db.backends.postgresql')
        self.assertTrue(report['debug'])
        self.assertEqual(report['hosts'], ['localhost', '127.0.0.1'])
        self.assertTrue(report['secret'])

    def test_production_uses_its_own_database_debug_off_and_supplied_configuration(self):
        """Catches production sharing staging data, enabling debug, or ignoring deployment settings."""
        result = run_django(SETTINGS_REPORT, environment='production', variables={
            'DJANGO_SECRET_KEY': 'explicit-test-only-secret',
            'DJANGO_ALLOWED_HOSTS': ' example.com, www.example.com, ',
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            'database': 'slanberg_production', 'debug': False,
            'engine': 'django.db.backends.postgresql',
            'hosts': ['example.com', 'www.example.com'], 'secret': 'explicit-test-only-secret',
        })

    def test_postgresql_connection_uses_deployment_values(self):
        """Catches ignoring database credentials or connecting to the default host."""
        result = run_django("""
import json
from django.conf import settings
print(json.dumps({key: settings.DATABASES['default'][key]
                  for key in ('NAME', 'USER', 'PASSWORD', 'HOST', 'PORT')}))
""", variables={'POSTGRES_DB': 'custom_db', 'POSTGRES_USER': 'operator',
                'POSTGRES_PASSWORD': 'test-only', 'POSTGRES_HOST': 'database.internal',
                'POSTGRES_PORT': '5433'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            'NAME': 'custom_db', 'USER': 'operator', 'PASSWORD': 'test-only',
            'HOST': 'database.internal', 'PORT': '5433',
        })

    def test_unknown_database_engine_fails_at_startup(self):
        """Catches a typo silently falling back to a different database."""
        result = run_django(SETTINGS_REPORT, variables={'DJANGO_DB_ENGINE': 'postgre'})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DJANGO_DB_ENGINE', result.stderr)

    def test_production_without_a_secret_fails_at_startup(self):
        """Catches silently using a development secret in production."""
        for variables in ({}, {'DJANGO_SECRET_KEY': ''}):
            with self.subTest(variables=variables):
                result = run_django(SETTINGS_REPORT, environment='production', variables=variables)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('DJANGO_SECRET_KEY', result.stderr)
                self.assertEqual(result.stdout, '')

    def test_invalid_environment_fails_instead_of_selecting_a_database(self):
        """Catches a misspelled environment silently using real or staging data."""
        for environment in ('prod', 'STAGING', ''):
            with self.subTest(environment=environment):
                result = run_django(SETTINGS_REPORT, environment=environment)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('APP_ENV', result.stderr)
                self.assertEqual(result.stdout, '')

    def test_fresh_production_migrations_create_no_sample_accounts_or_teams(self):
        """Catches staging sample identities being installed into a fresh production database."""
        with temporary_database() as database:
            result = run_django('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from teams.models import Team
call_command('migrate', verbosity=0)
print(json.dumps([get_user_model().objects.count(), Team.objects.count()]))
''', environment='production', variables={'DJANGO_SECRET_KEY': 'test-only-secret'}, database=database)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [0, 0])

    def test_selecting_production_does_not_remove_existing_data(self):
        """Catches environment selection cleaning sample data out of an already populated database."""
        with temporary_database() as database:
            staging = run_django('''
from django.core.management import call_command
from tests.helpers import approve_seed_cutover
approve_seed_cutover()
call_command('migrate', verbosity=0)
''', database=database)
            self.assertEqual(staging.returncode, 0, staging.stderr)
            result = run_django('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model
from teams.models import Team
call_command('migrate', verbosity=0)
print(json.dumps([get_user_model().objects.count(), Team.objects.count()]))
''', environment='production', variables={'DJANGO_SECRET_KEY': 'test-only-secret'}, database=database)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [8, 2])

    def test_environment_cookies_do_not_overwrite_each_other_on_localhost(self):
        """Catches login or CSRF cookies colliding when both environments share a host."""
        cookies = {}
        for environment in ('production', 'staging'):
            result = run_django("""
import json
from django.conf import settings
print(json.dumps([settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME]))
""", environment=environment, variables={'DJANGO_SECRET_KEY': 'test-only-secret'})
            self.assertEqual(result.returncode, 0, result.stderr)
            cookies[environment] = json.loads(result.stdout)
        self.assertTrue(set(cookies['production']).isdisjoint(cookies['staging']))
