"""Browser reload is opt-in for staging and unavailable in production."""
from django.test import SimpleTestCase

from tests.helpers import run_django


class BrowserReloadTests(SimpleTestCase):
    def test_reload_script_is_only_served_by_opted_in_staging(self):
        """Catches missing admin integration or exposing the reload endpoint in production."""
        code = '''
import django
from django.test import Client, override_settings
django.setup()
with override_settings(ALLOWED_HOSTS=['testserver'], STORAGES={
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}):
    client = Client()
    page = client.get('/admin/login/')
    print('script=' + str(b'django-browser-reload' in page.content))
    events = client.get('/__reload__/events/')
    print('events=' + str(events.status_code))
    events.close()
'''
        for environment, enabled, expected in (
            ('staging', '1', 'script=True\nevents=200'),
            ('staging', '0', 'script=False\nevents=404'),
            ('production', '1', 'script=False\nevents=404'),
        ):
            with self.subTest(environment=environment, enabled=enabled):
                result = run_django(code, environment=environment, variables={
                    'DJANGO_BROWSER_RELOAD': enabled,
                    'DJANGO_SECRET_KEY': 'test-only-secret',
                })
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)
